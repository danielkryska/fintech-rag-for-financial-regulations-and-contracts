data "aws_partition" "current" {}
data "aws_caller_identity" "current" {}
data "aws_region" "current" {}

locals {
  tags = merge(var.tags, {
    Environment = var.env
  })

  default_event_bus_arn = "arn:${data.aws_partition.current.partition}:events:${data.aws_region.current.region}:${data.aws_caller_identity.current.account_id}:event-bus/default"

  workflow_queue_arns = [
    var.orchestrator_queue_arn,
    var.pdf_queue_arn,
    var.pii_queue_arn,
    var.temp_reg_queue_arn,
  ]

  chunks_table_arn      = "arn:${data.aws_partition.current.partition}:dynamodb:${data.aws_region.current.region}:${data.aws_caller_identity.current.account_id}:table/${var.chunks_table_name}"
  pii_map_index_arn     = "${var.pii_map_table_arn}/index/GSI1"
  opensearch_domain_arn = "arn:${data.aws_partition.current.partition}:es:${data.aws_region.current.region}:${data.aws_caller_identity.current.account_id}:domain/${var.name_prefix}-opensearch-${var.env}"

  bedrock_rerank_model_arn = var.rerank_bedrock_model_arn != "" ? var.rerank_bedrock_model_arn : (
    "arn:${data.aws_partition.current.partition}:bedrock:${data.aws_region.current.region}::foundation-model/amazon.rerank-v1:0"
  )
}

# AWS requires these ENI actions for a VPC Lambda; they are the documented
# exception to the no-wildcard-resource rule.
data "aws_iam_policy_document" "eni" {
  statement {
    sid    = "VpcNetworkInterfaces"
    effect = "Allow"

    actions = [
      "ec2:AssignPrivateIpAddresses",
      "ec2:CreateNetworkInterface",
      "ec2:DeleteNetworkInterface",
      "ec2:DescribeNetworkInterfaces",
      "ec2:UnassignPrivateIpAddresses",
    ]

    resources = ["*"]
  }
}

# API Gateway needs an account-level CloudWatch Logs role before a stage may write
# access logs. The permissions are scoped to this API's log group; no wildcard
# resource is used.
data "aws_iam_policy_document" "apigw_assume_role" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["apigateway.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "apigw_cloudwatch" {
  name                 = "${var.name_prefix}-apigw-cloudwatch-${var.env}"
  description          = "Allows API Gateway to write JSON access logs (${var.env})"
  assume_role_policy   = data.aws_iam_policy_document.apigw_assume_role.json
  permissions_boundary = var.permission_boundary_arn

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-apigw-cloudwatch-${var.env}"
  })
}

data "aws_iam_policy_document" "apigw_cloudwatch" {
  statement {
    sid       = "CreateAccessLogGroup"
    effect    = "Allow"
    actions   = ["logs:CreateLogGroup"]
    resources = [aws_cloudwatch_log_group.access.arn]
  }

  statement {
    sid    = "WriteAccessLogs"
    effect = "Allow"
    actions = [
      "logs:CreateLogStream",
      "logs:DescribeLogStreams",
      "logs:PutLogEvents",
    ]
    resources = ["${aws_cloudwatch_log_group.access.arn}:*"]
  }
}

resource "aws_iam_policy" "apigw_cloudwatch" {
  name        = "${var.name_prefix}-apigw-cloudwatch-${var.env}"
  description = "Scoped CloudWatch Logs access for API Gateway (${var.env})"
  policy      = data.aws_iam_policy_document.apigw_cloudwatch.json

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-apigw-cloudwatch-${var.env}"
  })
}

resource "aws_iam_role_policy_attachment" "apigw_cloudwatch" {
  role       = aws_iam_role.apigw_cloudwatch.name
  policy_arn = aws_iam_policy.apigw_cloudwatch.arn
}

data "aws_iam_policy_document" "lambda_assume_role" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "file_service" {
  name                 = "${var.name_prefix}-file-service-${var.env}"
  description          = "File service Lambda execution role (${var.env})"
  assume_role_policy   = data.aws_iam_policy_document.lambda_assume_role.json
  permissions_boundary = var.permission_boundary_arn

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-file-service-${var.env}"
  })
}

resource "aws_iam_role" "authorizer" {
  name                 = "${var.name_prefix}-authorizer-${var.env}"
  description          = "API Gateway authorizer Lambda execution role (${var.env})"
  assume_role_policy   = data.aws_iam_policy_document.lambda_assume_role.json
  permissions_boundary = var.permission_boundary_arn

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-authorizer-${var.env}"
  })
}

data "aws_iam_policy_document" "file_service" {
  statement {
    sid       = "WriteOwnLogs"
    effect    = "Allow"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.file_service.arn}:*"]
  }

  statement {
    sid    = "DocumentsTable"
    effect = "Allow"
    actions = [
      "dynamodb:GetItem",
      "dynamodb:PutItem",
      "dynamodb:UpdateItem",
      "dynamodb:Query",
    ]
    resources = [
      aws_dynamodb_table.documents.arn,
      "${aws_dynamodb_table.documents.arn}/index/GSI1",
    ]
  }

  statement {
    sid       = "RawDocuments"
    effect    = "Allow"
    actions   = ["s3:PutObject", "s3:GetObject"]
    resources = ["${aws_s3_bucket.raw_docs.arn}/raw/*"]
  }

  statement {
    sid       = "ProcessedObjects"
    effect    = "Allow"
    actions   = ["s3:GetObject"]
    resources = ["${var.processed_bucket_arn}/processed/*"]
  }

  statement {
    sid       = "PublishProcessed"
    effect    = "Allow"
    actions   = ["events:PutEvents"]
    resources = [local.default_event_bus_arn]
  }

  statement {
    sid       = "WormAuditAppend"
    effect    = "Allow"
    actions   = ["s3:PutObject"]
    resources = ["${var.audit_bucket_arn}/audit/*"]
  }

  statement {
    sid    = "RegistrationQueue"
    effect = "Allow"
    actions = [
      "sqs:ChangeMessageVisibility",
      "sqs:DeleteMessage",
      "sqs:GetQueueAttributes",
      "sqs:ReceiveMessage",
    ]
    resources = [aws_sqs_queue.file_reg.arn]
  }

  statement {
    sid    = "TempMetaTable"
    effect = "Allow"
    actions = [
      "dynamodb:GetItem",
      "dynamodb:UpdateItem",
    ]
    resources = [var.temp_meta_table_arn]
  }

  statement {
    sid       = "SendWorkflowJobs"
    effect    = "Allow"
    actions   = ["sqs:SendMessage"]
    resources = local.workflow_queue_arns
  }

  statement {
    sid    = "SharedKey"
    effect = "Allow"
    actions = [
      "kms:Decrypt",
      "kms:DescribeKey",
      "kms:GenerateDataKey",
    ]
    resources = [var.kms_key_arn]
  }

  # AWS requires these ENI actions for a VPC Lambda; they are the documented
  # exception to the no-wildcard-resource rule.
  statement {
    sid    = "VpcNetworkInterfaces"
    effect = "Allow"
    actions = [
      "ec2:AssignPrivateIpAddresses",
      "ec2:CreateNetworkInterface",
      "ec2:DeleteNetworkInterface",
      "ec2:DescribeNetworkInterfaces",
      "ec2:UnassignPrivateIpAddresses",
    ]
    resources = ["*"]
  }
}

resource "aws_iam_policy" "file_service" {
  name        = "${var.name_prefix}-file-service-${var.env}"
  description = "Least-privilege file service access (${var.env})"
  policy      = data.aws_iam_policy_document.file_service.json

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-file-service-${var.env}"
  })
}

resource "aws_iam_role_policy_attachment" "file_service" {
  role       = aws_iam_role.file_service.name
  policy_arn = aws_iam_policy.file_service.arn
}

data "aws_iam_policy_document" "authorizer" {
  statement {
    sid       = "WriteOwnLogs"
    effect    = "Allow"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.authorizer.arn}:*"]
  }

  # AWS requires these ENI actions for a VPC Lambda; they are the documented
  # exception to the no-wildcard-resource rule.
  statement {
    sid    = "VpcNetworkInterfaces"
    effect = "Allow"
    actions = [
      "ec2:AssignPrivateIpAddresses",
      "ec2:CreateNetworkInterface",
      "ec2:DeleteNetworkInterface",
      "ec2:DescribeNetworkInterfaces",
      "ec2:UnassignPrivateIpAddresses",
    ]
    resources = ["*"]
  }
}

resource "aws_iam_policy" "authorizer" {
  name        = "${var.name_prefix}-authorizer-${var.env}"
  description = "Authorizer logs only (${var.env})"
  policy      = data.aws_iam_policy_document.authorizer.json

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-authorizer-${var.env}"
  })
}

resource "aws_iam_role_policy_attachment" "authorizer" {
  role       = aws_iam_role.authorizer.name
  policy_arn = aws_iam_policy.authorizer.arn
}

resource "aws_iam_role" "bff" {
  name                 = "${var.name_prefix}-bff-${var.env}"
  description          = "Query BFF Lambda execution role (${var.env})"
  assume_role_policy   = data.aws_iam_policy_document.lambda_assume_role.json
  permissions_boundary = var.permission_boundary_arn

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-bff-${var.env}"
  })
}

resource "aws_iam_role" "pii_hydration" {
  name                 = "${var.name_prefix}-pii-hydration-${var.env}"
  description          = "PII hydration worker Lambda execution role (${var.env})"
  assume_role_policy   = data.aws_iam_policy_document.lambda_assume_role.json
  permissions_boundary = var.permission_boundary_arn

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-pii-hydration-${var.env}"
  })
}

resource "aws_iam_role" "query_prep" {
  name                 = "${var.name_prefix}-query-prep-${var.env}"
  description          = "Query preparation worker Lambda execution role (${var.env})"
  assume_role_policy   = data.aws_iam_policy_document.lambda_assume_role.json
  permissions_boundary = var.permission_boundary_arn

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-query-prep-${var.env}"
  })
}

resource "aws_iam_role" "retrieve" {
  name                 = "${var.name_prefix}-retrieve-${var.env}"
  description          = "Retrieval worker Lambda execution role (${var.env})"
  assume_role_policy   = data.aws_iam_policy_document.lambda_assume_role.json
  permissions_boundary = var.permission_boundary_arn

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-retrieve-${var.env}"
  })
}

resource "aws_iam_role" "context_builder" {
  name                 = "${var.name_prefix}-context-builder-${var.env}"
  description          = "Context builder Lambda execution role (${var.env})"
  assume_role_policy   = data.aws_iam_policy_document.lambda_assume_role.json
  permissions_boundary = var.permission_boundary_arn

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-context-builder-${var.env}"
  })
}

data "aws_iam_policy_document" "bff" {
  statement {
    sid       = "WriteOwnLogs"
    effect    = "Allow"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.bff.arn}:*"]
  }

  statement {
    sid       = "QuestionRecords"
    effect    = "Allow"
    actions   = ["dynamodb:GetItem", "dynamodb:PutItem"]
    resources = [aws_dynamodb_table.questions.arn]
  }

  statement {
    sid       = "ReserveQuota"
    effect    = "Allow"
    actions   = ["dynamodb:UpdateItem"]
    resources = [aws_dynamodb_table.quota.arn]
  }

  statement {
    sid       = "FeedbackRecords"
    effect    = "Allow"
    actions   = ["dynamodb:PutItem"]
    resources = [aws_dynamodb_table.feedback.arn]
  }

  statement {
    sid       = "ReadCitedChunks"
    effect    = "Allow"
    actions   = ["dynamodb:GetItem"]
    resources = [local.chunks_table_arn]
  }

  statement {
    sid       = "SendHydrationJob"
    effect    = "Allow"
    actions   = ["sqs:SendMessage"]
    resources = [var.pii_hydration_queue_arn]
  }

  statement {
    sid       = "WormAuditAppend"
    effect    = "Allow"
    actions   = ["s3:PutObject"]
    resources = ["${var.audit_bucket_arn}/audit/*"]
  }

  statement {
    sid    = "SharedKey"
    effect = "Allow"
    actions = [
      "kms:Decrypt",
      "kms:DescribeKey",
      "kms:GenerateDataKey*",
    ]
    resources = [var.kms_key_arn]
  }

  statement {
    sid       = "ReadClientSecret"
    effect    = "Allow"
    actions   = ["secretsmanager:GetSecretValue"]
    resources = [var.secret_arns["oidc/rag-bff"]]
  }

  source_policy_documents = [data.aws_iam_policy_document.eni.json]
}

data "aws_iam_policy_document" "pii_hydration" {
  statement {
    sid       = "WriteOwnLogs"
    effect    = "Allow"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.pii_hydration.arn}:*"]
  }

  statement {
    sid    = "PiiEntityRegistry"
    effect = "Allow"
    actions = [
      "dynamodb:GetItem",
      "dynamodb:PutItem",
      "dynamodb:Query",
      "dynamodb:UpdateItem",
    ]
    resources = [var.pii_map_table_arn, local.pii_map_index_arn]
  }

  statement {
    sid       = "PiiKeyEnvelope"
    effect    = "Allow"
    actions   = ["kms:Decrypt", "kms:GenerateDataKey"]
    resources = [var.pii_kms_key_arn]
  }

  # DynamoDB SSE with a customer managed key authorizes the caller, not a
  # service principal, and needs the wider DynamoDB encryption action set.
  statement {
    sid    = "PiiKeyDynamoDb"
    effect = "Allow"
    actions = [
      "kms:CreateGrant",
      "kms:Decrypt",
      "kms:DescribeKey",
      "kms:Encrypt",
      "kms:GenerateDataKey*",
      "kms:ReEncrypt*",
    ]
    resources = [var.pii_kms_key_arn]
  }

  statement {
    sid       = "SendQueryPrepJob"
    effect    = "Allow"
    actions   = ["sqs:SendMessage"]
    resources = [var.query_prep_queue_arn]
  }

  statement {
    sid       = "WormAuditAppend"
    effect    = "Allow"
    actions   = ["s3:PutObject"]
    resources = ["${var.audit_bucket_arn}/audit/*"]
  }

  statement {
    sid    = "SharedKey"
    effect = "Allow"
    actions = [
      "kms:Decrypt",
      "kms:DescribeKey",
      "kms:GenerateDataKey*",
    ]
    resources = [var.kms_key_arn]
  }

  statement {
    sid       = "ReadClientSecret"
    effect    = "Allow"
    actions   = ["secretsmanager:GetSecretValue"]
    resources = [var.secret_arns["oidc/rag-pii-hydration"]]
  }

  source_policy_documents = [data.aws_iam_policy_document.eni.json]
}

data "aws_iam_policy_document" "query_prep" {
  statement {
    sid       = "WriteOwnLogs"
    effect    = "Allow"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.query_prep.arn}:*"]
  }

  statement {
    sid       = "SendRetrieveJob"
    effect    = "Allow"
    actions   = ["sqs:SendMessage"]
    resources = [var.retrieve_queue_arn]
  }

  statement {
    sid       = "ReadGlossary"
    effect    = "Allow"
    actions   = ["dynamodb:BatchGetItem"]
    resources = [aws_dynamodb_table.glossary.arn]
  }

  statement {
    sid       = "ReadClassifierModels"
    effect    = "Allow"
    actions   = ["s3:GetObject"]
    resources = ["${var.classifier_model_bucket_arn}/*"]
  }

  statement {
    sid       = "WormAuditAppend"
    effect    = "Allow"
    actions   = ["s3:PutObject"]
    resources = ["${var.audit_bucket_arn}/audit/*"]
  }

  statement {
    sid    = "SharedKey"
    effect = "Allow"
    actions = [
      "kms:Decrypt",
      "kms:DescribeKey",
      "kms:GenerateDataKey*",
    ]
    resources = [var.kms_key_arn]
  }

  statement {
    sid       = "ReadClientSecret"
    effect    = "Allow"
    actions   = ["secretsmanager:GetSecretValue"]
    resources = [var.secret_arns["oidc/rag-query-prep"]]
  }

  source_policy_documents = [data.aws_iam_policy_document.eni.json]
}

data "aws_iam_policy_document" "retrieve" {
  statement {
    sid       = "WriteOwnLogs"
    effect    = "Allow"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.retrieve.arn}:*"]
  }

  statement {
    sid       = "SendContextJob"
    effect    = "Allow"
    actions   = ["sqs:SendMessage"]
    resources = [var.context_builder_queue_arn]
  }

  statement {
    sid       = "ReadChunksIndex"
    effect    = "Allow"
    actions   = ["es:ESHttpGet", "es:ESHttpHead", "es:ESHttpPost"]
    resources = ["${local.opensearch_domain_arn}/rag-chunks*"]
  }

  statement {
    sid       = "RerankTopPassages"
    effect    = "Allow"
    actions   = ["bedrock:Rerank"]
    resources = [local.bedrock_rerank_model_arn]
  }

  statement {
    sid       = "WormAuditAppend"
    effect    = "Allow"
    actions   = ["s3:PutObject"]
    resources = ["${var.audit_bucket_arn}/audit/*"]
  }

  statement {
    sid    = "SharedKey"
    effect = "Allow"
    actions = [
      "kms:Decrypt",
      "kms:DescribeKey",
      "kms:GenerateDataKey*",
    ]
    resources = [var.kms_key_arn]
  }

  statement {
    sid       = "ReadClientSecret"
    effect    = "Allow"
    actions   = ["secretsmanager:GetSecretValue"]
    resources = compact([var.secret_arns["oidc/rag-retrieve"], try(var.secret_arns["llm/api-key"], "")])
  }

  source_policy_documents = [data.aws_iam_policy_document.eni.json]
}

data "aws_iam_policy_document" "context_builder" {
  statement {
    sid       = "WriteOwnLogs"
    effect    = "Allow"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.context_builder.arn}:*"]
  }

  statement {
    sid       = "ReadChunkItems"
    effect    = "Allow"
    actions   = ["dynamodb:BatchGetItem"]
    resources = [local.chunks_table_arn]
  }

  statement {
    sid    = "PiiEntityRegistry"
    effect = "Allow"
    actions = [
      "dynamodb:GetItem",
      "dynamodb:Query",
    ]
    resources = [var.pii_map_table_arn, local.pii_map_index_arn]
  }

  statement {
    sid       = "PiiKeyDecrypt"
    effect    = "Allow"
    actions   = ["kms:Decrypt"]
    resources = [var.pii_kms_key_arn]
  }

  # DynamoDB SSE with a customer managed key authorizes the caller, not a
  # service principal, and needs the wider DynamoDB encryption action set.
  statement {
    sid    = "PiiKeyDynamoDb"
    effect = "Allow"
    actions = [
      "kms:CreateGrant",
      "kms:Decrypt",
      "kms:DescribeKey",
      "kms:Encrypt",
      "kms:GenerateDataKey*",
      "kms:ReEncrypt*",
    ]
    resources = [var.pii_kms_key_arn]
  }

  statement {
    sid       = "SendAnswerJob"
    effect    = "Allow"
    actions   = ["sqs:SendMessage"]
    resources = [var.answer_queue_arn]
  }

  statement {
    sid       = "WormAuditAppend"
    effect    = "Allow"
    actions   = ["s3:PutObject"]
    resources = ["${var.audit_bucket_arn}/audit/*"]
  }

  statement {
    sid    = "SharedKey"
    effect = "Allow"
    actions = [
      "kms:Decrypt",
      "kms:DescribeKey",
      "kms:GenerateDataKey*",
    ]
    resources = [var.kms_key_arn]
  }

  statement {
    sid       = "ReadClientSecret"
    effect    = "Allow"
    actions   = ["secretsmanager:GetSecretValue"]
    resources = [var.secret_arns["oidc/rag-context-builder"]]
  }

  source_policy_documents = [data.aws_iam_policy_document.eni.json]
}

resource "aws_iam_policy" "bff" {
  name        = "${var.name_prefix}-bff-${var.env}"
  description = "Least-privilege query BFF access (${var.env})"
  policy      = data.aws_iam_policy_document.bff.json

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-bff-${var.env}"
  })
}

resource "aws_iam_policy" "pii_hydration" {
  name        = "${var.name_prefix}-pii-hydration-${var.env}"
  description = "Least-privilege PII hydration access (${var.env})"
  policy      = data.aws_iam_policy_document.pii_hydration.json

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-pii-hydration-${var.env}"
  })
}

resource "aws_iam_policy" "query_prep" {
  name        = "${var.name_prefix}-query-prep-${var.env}"
  description = "Least-privilege query preparation access (${var.env})"
  policy      = data.aws_iam_policy_document.query_prep.json

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-query-prep-${var.env}"
  })
}

resource "aws_iam_policy" "retrieve" {
  name        = "${var.name_prefix}-retrieve-${var.env}"
  description = "Least-privilege retrieval access (${var.env})"
  policy      = data.aws_iam_policy_document.retrieve.json

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-retrieve-${var.env}"
  })
}

resource "aws_iam_policy" "context_builder" {
  name        = "${var.name_prefix}-context-builder-${var.env}"
  description = "Least-privilege context builder access (${var.env})"
  policy      = data.aws_iam_policy_document.context_builder.json

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-context-builder-${var.env}"
  })
}

resource "aws_iam_role_policy_attachment" "bff" {
  role       = aws_iam_role.bff.name
  policy_arn = aws_iam_policy.bff.arn
}

resource "aws_iam_role_policy_attachment" "pii_hydration" {
  role       = aws_iam_role.pii_hydration.name
  policy_arn = aws_iam_policy.pii_hydration.arn
}

resource "aws_iam_role_policy_attachment" "query_prep" {
  role       = aws_iam_role.query_prep.name
  policy_arn = aws_iam_policy.query_prep.arn
}

resource "aws_iam_role_policy_attachment" "retrieve" {
  role       = aws_iam_role.retrieve.name
  policy_arn = aws_iam_policy.retrieve.arn
}

resource "aws_iam_role_policy_attachment" "context_builder" {
  role       = aws_iam_role.context_builder.name
  policy_arn = aws_iam_policy.context_builder.arn
}

data "aws_iam_policy_document" "glossary_seed_assume_role" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRole"]

    principals {
      type        = "AWS"
      identifiers = ["arn:${data.aws_partition.current.partition}:iam::${data.aws_caller_identity.current.account_id}:root"]
    }
  }
}

# The seed script is the only writer of the versioned glossary; runtime workers
# read it. Local MiniStack ignores IAM and uses the bootstrap credentials.
resource "aws_iam_role" "glossary_seed" {
  name                 = "${var.name_prefix}-glossary-seed-${var.env}"
  description          = "Runs the idempotent glossary seed (${var.env})"
  assume_role_policy   = data.aws_iam_policy_document.glossary_seed_assume_role.json
  permissions_boundary = var.permission_boundary_arn

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-glossary-seed-${var.env}"
  })
}

data "aws_iam_policy_document" "glossary_seed" {
  statement {
    sid       = "SeedGlossary"
    effect    = "Allow"
    actions   = ["dynamodb:PutItem"]
    resources = [aws_dynamodb_table.glossary.arn]
  }

  statement {
    sid    = "SharedKey"
    effect = "Allow"
    actions = [
      "kms:Decrypt",
      "kms:DescribeKey",
      "kms:GenerateDataKey*",
    ]
    resources = [var.kms_key_arn]
  }
}

resource "aws_iam_policy" "glossary_seed" {
  name        = "${var.name_prefix}-glossary-seed-${var.env}"
  description = "Writes glossary items at one version (${var.env})"
  policy      = data.aws_iam_policy_document.glossary_seed.json

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-glossary-seed-${var.env}"
  })
}

resource "aws_iam_role_policy_attachment" "glossary_seed" {
  role       = aws_iam_role.glossary_seed.name
  policy_arn = aws_iam_policy.glossary_seed.arn
}
