# Security

The security baseline for the v1 system. ADRs are the source of truth for decisions; this file
records the committed implementation baseline derived from them. The local, gitignored working
plan under `docs/plans/v1/` is a working copy; if the two differ, the ADRs and this file win.

**Authoritative ADRs:** ADR-0006 (data lifecycle), ADR-0007 (encryption), ADR-0008 (private
ingress), ADR-0011 (query-time permissions), ADR-0013 (guardrails), ADR-0021 (backup).

## v1 security baseline

No component reaches AWS over the internet. The only outbound path is the production-only LLM egress: the answer worker, the retrieve-rerank worker's single query rewrite, and the evaluation judge call the approved DeepSeek and judge endpoint(s) through a dedicated internet gateway and NAT, and only the dedicated LLM egress subnets carry a default route (see LLM API egress below). No other subnet has a default route; every AWS API call goes through a VPC endpoint; every store is encrypted with KMS and denies non-TLS access. The local profile has no public egress. The emulator doesn't enforce networking, so these rules are proved by code review, TFLint and the release checklist, not by local runs.
Network (network/vpc, applied once per environment)
Item
Setting
VPC
10.40.0.0/16, DNS support and DNS hostnames on, default security group with no rules; prod adds one internet gateway and one NAT gateway per AZ for the LLM egress only
Subnets (prod: 3 AZs; local: 1 AZ)
app 10.40.0.0/20, 10.40.16.0/20, 10.40.32.0/20; data 10.40.64.0/22, 10.40.68.0/22, 10.40.72.0/22; endpoints 10.40.80.0/24, 10.40.81.0/24, 10.40.82.0/24. All private. Prod also creates LLM egress subnets: public 10.40.96.0/24, 10.40.97.0/24, 10.40.98.0/24 for the NAT gateways, and private 10.40.112.0/24, 10.40.113.0/24, 10.40.114.0/24 for the answer, rewrite, and judge calls; local creates neither
Route tables
One per AZ for app, data, and endpoints; routes only to local and to the gateway endpoints. Prod adds an LLM egress public route table (0.0.0.0/0 to the internet gateway) and an LLM egress private route table (0.0.0.0/0 to the NAT), associated only with the LLM egress subnets
Gateway endpoints
s3, dynamodb; policies allow only rag-* buckets and tables plus the regional ECR layer bucket for image pulls
Interface endpoints (private DNS on)
sqs, kms, secretsmanager, sts, logs, monitoring, events, lambda, execute-api, ecr.api, ecr.dkr, ecs, ecs-agent, ecs-telemetry, bedrock-runtime, bedrock-agent-runtime (Rerank), sagemaker.runtime
Endpoint security group
Ingress TCP 443 only from the app security groups; no egress rules needed
Endpoint policies
Allow only when aws:PrincipalAccount equals the account id
Flow logs
All traffic, to a KMS-encrypted log group, 90 days
Outputs (read by infrastructure/ through terraform_remote_state)
VPC id, subnet ids per tier, endpoint SG id, endpoint ids (S3, DynamoDB, execute-api), route table ids
Security groups (in each module's security_groups.tf)
• lambda-<slice>: egress 443 to the endpoint SG and the OpenSearch SG only. In prod, the answer and retrieve Lambdas also allow egress 443 to var.llm_egress_cidrs and run in the LLM egress private subnets.
• opensearch: ingress 443 from the indexing and retrieve Lambda SGs.
• valkey: ingress 6379 from the answer worker and edge stream SGs.
• alb-edge (internal ALB): ingress 443 from var.client_vpn_cidr; egress 8080 to edge-stream.
• ecs-<service>: ingress only from its ALB SG (edge stream) or none (workers); egress 443 to endpoints, 6379 to Valkey.
IAM
• One execution role per Lambda function or ECS task, in the slice's iam.tf. Actions are listed per resource ARN; no * resources, with two documented exceptions. ec2:*NetworkInterface* actions are required for VPC Lambdas. ecr:GetAuthorizationToken is required by the ECS task execution and SageMaker endpoint roles to pull images; the API is account-level, so AWS does not support resource-scoped permissions and the statement must use resources = ["*"].
• Every role has the permission boundary rag-boundary-<env> from modules/shared/iam.tf. The boundary denies iam:*, organizations:*, kms:ScheduleKeyDeletion and any S3 or DynamoDB action outside rag-*.
• S3 bucket policies deny aws:SecureTransport = false, and deny requests where aws:SourceVpce isn't the S3 endpoint. The second statement sits behind var.enforce_vpce (true in prod, false locally, because the emulator has no endpoint ids).
Encryption (ADR-0007)
Key
Used by
Notes
alias/rag-<env>
S3, DynamoDB, SQS, logs, OpenSearch, Secrets Manager
Rotation on; multi-Region in prod (ADR-0021)
alias/rag-pii-map-<env>
rag-pii-map table and the PII block in messages
Dedicated, tightly scoped: only the PII redaction, PII hydration and context-builder roles may use it (ADR-0025)
alias/rag-models-<env> (asymmetric, SIGN_VERIFY, RSA 2048)
Signs `active.json` when `publish_models.py` is given a signing key
The loader verifies each file's SHA-256 and size from `active.json`; it does not verify the KMS signature at load yet, so signing is not a load-time control (residual risk: docs/v1-scope.md)
Stores
• S3: block all public access, versioning, SSE-KMS with bucket key, access logs to rag-access-logs-<env>. Object Lock on rag-processed and rag-audit: mode GOVERNANCE locally with 1-day retention; mode COMPLIANCE in prod with retention from var.worm_retention_days. Take that value from ADR-0006, and if ADR-0006 doesn't state it, add it there. Temporary buckets expire objects after 1 day.
• DynamoDB: SSE with the KMS key (rag-pii-map uses the dedicated key), point-in-time recovery and deletion protection in prod.
• SQS: SSE-KMS, a DLQ per queue, maxReceiveCount = 3, and a redrive-allow policy on each DLQ.
• OpenSearch: VPC only, encryption at rest, node-to-node encryption, HTTPS enforced with policy Policy-Min-TLS-1-2-PFS-2023-10, fine-grained access control with IAM role mapping. The indexing role gets write; the retrieve role gets read on rag-chunks* only.
• ElastiCache Valkey: in-transit encryption, at-rest encryption, an RBAC user per service. Locally: no TLS, password from .env.local.
• Secrets Manager: rag/<env>/oidc/<client> holds each Keycloak client secret; read once at cold start and cached for 5 minutes.
LLM API egress (v1 exception)
• The answer worker (DeepSeek), the retrieve-rerank worker's single query-rewrite call, and the evaluation judge are the only components allowed to reach the public internet. They call the approved OpenAI-standard endpoint(s) over HTTPS.
• Production: a dedicated internet gateway and NAT gateway per AZ are the only route, and the answer and retrieve security groups allow egress 443 only to the approved LLM CIDRs; no other destination is allowed.
• Local: the workers call a local OpenAI-compatible endpoint (Ollama, on the host or inside the Docker network); the local profile has no public egress.
• The LLM API key lives in Secrets Manager, read through `LLM_SECRET_ARN` and cached for five minutes; the Lambda environment carries the ARN, not the key, and the LLM settings carry no key. The key is never logged or sent to the browser.

Application rules (enforced in commons)
• JWTs: RS256 only; check iss, aud, exp, nbf and azp; JWKS cached 10 minutes; any failure is a permanent INVALID_TOKEN.
• Logs carry ids, counts, codes, and document metadata only: document id, tenant, pipeline stage, size in bytes, and document name (`docName`). They never carry question text, chunk text, document content, or PII values. A log filter in commons/telemetry drops any field named in a deny list (question, text, content, piiBlock, value, prompt, answer). A deployment whose filenames can carry personal data removes `docName` from the logged fields.
• Every entitlement check fails closed: missing or empty entitlements mean no retrieval call is made.
