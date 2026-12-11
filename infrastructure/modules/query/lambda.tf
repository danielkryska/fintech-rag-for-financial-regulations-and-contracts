locals {
  file_service_function_name    = "${var.name_prefix}-file-service-${var.env}"
  authorizer_function_name      = "${var.name_prefix}-authorizer-${var.env}"
  bff_function_name             = "${var.name_prefix}-bff-${var.env}"
  pii_hydration_function_name   = "${var.name_prefix}-pii-hydration-${var.env}"
  query_prep_function_name      = "${var.name_prefix}-query-prep-${var.env}"
  retrieve_function_name        = "${var.name_prefix}-retrieve-${var.env}"
  context_builder_function_name = "${var.name_prefix}-context-builder-${var.env}"

  retrieve_subnet_ids = length(var.llm_egress_subnet_ids) > 0 ? var.llm_egress_subnet_ids : var.lambda_subnet_ids

  rerank_provider   = var.env == "prod" ? "bedrock" : "tei"
  rerank_model      = var.env == "prod" ? "amazon.rerank-v1:0" : "BAAI/bge-reranker-v2-m3"
  rerank_url        = var.env == "prod" ? "" : var.rerank_url
  rerank_timeout_ms = var.env == "prod" ? 300 : var.rerank_timeout_ms

  pipeline_common_env = {
    LOG_LEVEL                   = "INFO"
    ENV                         = var.env
    APP_ENV                     = var.env
    AWS_ENDPOINT_URL            = var.aws_endpoint_url
    AWS_ACCESS_KEY_ID           = "test"
    AWS_SECRET_ACCESS_KEY       = "test"
    AWS_S3_ADDRESSING_STYLE     = "path"
    AWS_REGION                  = data.aws_region.current.region
    AWS_DEFAULT_REGION          = data.aws_region.current.region
    OTEL_EXPORTER_OTLP_ENDPOINT = var.otel_endpoint
    OTEL_EXPORTER_OTLP_PROTOCOL = "grpc"
    OTEL_EXPORTER_OTLP_INSECURE = "true"
    OTEL_TRACES_ENABLED         = "true"
    OTEL_METRICS_ENABLED        = "true"
    OIDC_REALM                  = "rag"
    OIDC_ISSUER                 = var.oidc_issuer
    OIDC_JWKS_URL               = var.oidc_jwks_url
    OIDC_TOKEN_URL              = "${var.keycloak_internal_url}/realms/rag/protocol/openid-connect/token"
    OIDC_JWKS_CACHE_SECONDS     = "600"
    KEYCLOAK_URL                = var.keycloak_internal_url
    AUDIT_BUCKET                = var.audit_bucket
  }
}

# Tracing follows ADR-0017 (OpenTelemetry): both handlers receive OTEL_* settings
# that point at the collector. Lambda's built-in X-Ray mode stays at the default
# PassThrough because Active requires xray:Put* on Resource "*", which the
# SECURITY.md IAM baseline forbids; the OTLP exporter is the tracing path.

resource "aws_cloudwatch_log_group" "file_service" {
  name              = "/aws/lambda/${local.file_service_function_name}"
  retention_in_days = var.log_retention_days
  kms_key_id        = var.kms_key_arn

  tags = merge(local.tags, {
    Name = "/aws/lambda/${local.file_service_function_name}"
  })
}

resource "aws_cloudwatch_log_group" "authorizer" {
  name              = "/aws/lambda/${local.authorizer_function_name}"
  retention_in_days = var.log_retention_days
  kms_key_id        = var.kms_key_arn

  tags = merge(local.tags, {
    Name = "/aws/lambda/${local.authorizer_function_name}"
  })
}

# Runtime libraries live in one versioned layer, not in each handler zip: the
# function artifacts carry the `rag` package only, and a dependency change
# publishes a new layer version that both functions pick up together.
resource "aws_lambda_layer_version" "runtime" {
  layer_name          = "${var.name_prefix}-runtime-${var.env}"
  description         = "Third-party runtime dependencies for the RAG handlers (${var.env})"
  filename            = var.lambda_layer_path
  source_code_hash    = try(filebase64sha256(var.lambda_layer_path), null)
  compatible_runtimes = ["python3.12"]
  skip_destroy        = true

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_lambda_function" "file_service" {
  function_name = local.file_service_function_name
  description   = "Files API routes and rag-file-reg registration consumer (${var.env})"
  role          = aws_iam_role.file_service.arn
  handler       = "rag.file_service.main.lambda_handler"
  runtime       = "python3.12"
  timeout       = 30
  memory_size   = 512
  publish       = false

  filename         = var.lambda_package_path
  source_code_hash = try(filebase64sha256(var.lambda_package_path), null)
  layers           = [aws_lambda_layer_version.runtime.arn]

  environment {
    variables = {
      DOCUMENTS_TABLE             = aws_dynamodb_table.documents.name
      RAW_DOCS_BUCKET             = aws_s3_bucket.raw_docs.id
      PROCESSED_BUCKET            = var.processed_bucket
      AUDIT_BUCKET                = var.audit_bucket
      TEMP_META_TABLE             = var.temp_meta_table_name
      TEMP_META_TTL_DAYS          = tostring(var.temp_meta_ttl_days)
      ORCHESTRATOR_QUEUE_URL      = var.orchestrator_queue_url
      PDF_QUEUE_URL               = var.pdf_queue_url
      PII_QUEUE_URL               = var.pii_queue_url
      TEMP_REG_QUEUE_URL          = var.temp_reg_queue_url
      UPLOAD_URL_TTL_SECONDS      = "900"
      MAX_UPLOAD_BYTES            = "52428800"
      ENTITLEMENT_CACHE_SECONDS   = "60"
      CORS_ALLOW_ORIGIN           = var.cors_allow_origin
      KEYCLOAK_URL                = var.keycloak_internal_url
      OIDC_REALM                  = "rag"
      OIDC_ISSUER                 = var.oidc_issuer
      OIDC_TOKEN_URL              = "${var.keycloak_internal_url}/realms/rag/protocol/openid-connect/token"
      OIDC_CLIENT_ID              = "rag-ingest"
      OIDC_CLIENT_SECRET          = var.ingest_client_secret
      KEYCLOAK_ADMIN              = var.keycloak_admin
      KEYCLOAK_ADMIN_PASSWORD     = var.keycloak_admin_password
      FILE_INDEX_NAME             = var.file_index_name
      OPENSEARCH_URL              = var.opensearch_url
      LOG_LEVEL                   = "INFO"
      ENV                         = var.env
      APP_ENV                     = var.env
      AWS_ENDPOINT_URL            = var.aws_endpoint_url
      AWS_ACCESS_KEY_ID           = "test"
      AWS_SECRET_ACCESS_KEY       = "test"
      AWS_S3_ADDRESSING_STYLE     = "path"
      AWS_REGION                  = "eu-central-1"
      AWS_DEFAULT_REGION          = "eu-central-1"
      OTEL_EXPORTER_OTLP_ENDPOINT = var.otel_endpoint
      OTEL_EXPORTER_OTLP_PROTOCOL = "grpc"
      OTEL_EXPORTER_OTLP_INSECURE = "true"
      OTEL_TRACES_ENABLED         = "true"
      OTEL_METRICS_ENABLED        = "true"
      OTEL_SERVICE_NAME           = "rag-file-service"
    }
  }

  # The prod Lambda runs in the application subnets with the file-service SG.
  # MiniStack runs the worker in-process, so there is no VPC config locally.
  dynamic "vpc_config" {
    for_each = var.env == "prod" && length(var.lambda_subnet_ids) > 0 ? [1] : []

    content {
      subnet_ids         = var.lambda_subnet_ids
      security_group_ids = [aws_security_group.file_service.id]
    }
  }

  depends_on = [
    aws_cloudwatch_log_group.file_service,
    aws_iam_role_policy_attachment.file_service,
  ]

  tags = merge(local.tags, {
    Name = local.file_service_function_name
  })
}

resource "aws_lambda_function" "authorizer" {
  function_name = local.authorizer_function_name
  description   = "API Gateway REQUEST authorizer; authentication only (${var.env})"
  role          = aws_iam_role.authorizer.arn
  handler       = "rag.authorizer.main.lambda_handler"
  runtime       = "python3.12"
  timeout       = 10
  memory_size   = 256
  publish       = false

  filename         = var.lambda_package_path
  source_code_hash = try(filebase64sha256(var.lambda_package_path), null)
  layers           = [aws_lambda_layer_version.runtime.arn]

  environment {
    variables = {
      OIDC_ISSUER                 = var.oidc_issuer
      OIDC_JWKS_URL               = var.oidc_jwks_url
      OIDC_AUDIENCE               = var.oidc_audience
      OIDC_AZP_ALLOWLIST          = var.oidc_azp_allowlist
      OIDC_JWKS_CACHE_SECONDS     = "600"
      LOG_LEVEL                   = "INFO"
      ENV                         = var.env
      APP_ENV                     = var.env
      AWS_ENDPOINT_URL            = var.aws_endpoint_url
      AWS_ACCESS_KEY_ID           = "test"
      AWS_SECRET_ACCESS_KEY       = "test"
      AWS_REGION                  = "eu-central-1"
      AWS_DEFAULT_REGION          = "eu-central-1"
      OTEL_EXPORTER_OTLP_ENDPOINT = var.otel_endpoint
      OTEL_EXPORTER_OTLP_PROTOCOL = "grpc"
      OTEL_EXPORTER_OTLP_INSECURE = "true"
      OTEL_TRACES_ENABLED         = "true"
      OTEL_METRICS_ENABLED        = "true"
      OTEL_SERVICE_NAME           = "rag-authorizer"
    }
  }

  dynamic "vpc_config" {
    for_each = var.env == "prod" && length(var.lambda_subnet_ids) > 0 ? [1] : []

    content {
      subnet_ids         = var.lambda_subnet_ids
      security_group_ids = [aws_security_group.authorizer.id]
    }
  }

  depends_on = [
    aws_cloudwatch_log_group.authorizer,
    aws_iam_role_policy_attachment.authorizer,
  ]

  tags = merge(local.tags, {
    Name = local.authorizer_function_name
  })
}

resource "aws_lambda_permission" "file_service_api" {
  statement_id  = "AllowApiGatewayInvoke"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.file_service.function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_api_gateway_rest_api.this.execution_arn}/*"
}

resource "aws_lambda_permission" "authorizer_api" {
  statement_id  = "AllowApiGatewayAuthorizerInvoke"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.authorizer.function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_api_gateway_rest_api.this.execution_arn}/authorizers/*"
}

resource "aws_lambda_event_source_mapping" "file_reg" {
  count = var.enable_file_reg_event_source ? 1 : 0

  event_source_arn        = aws_sqs_queue.file_reg.arn
  function_name           = aws_lambda_function.file_service.function_name
  enabled                 = true
  batch_size              = 1
  function_response_types = ["ReportBatchItemFailures"]

  depends_on = [aws_iam_role_policy_attachment.file_service]
}

resource "aws_cloudwatch_log_group" "bff" {
  name              = "/aws/lambda/${local.bff_function_name}"
  retention_in_days = var.log_retention_days
  kms_key_id        = var.kms_key_arn

  tags = merge(local.tags, {
    Name = "/aws/lambda/${local.bff_function_name}"
  })
}

resource "aws_cloudwatch_log_group" "pii_hydration" {
  name              = "/aws/lambda/${local.pii_hydration_function_name}"
  retention_in_days = var.log_retention_days
  kms_key_id        = var.kms_key_arn

  tags = merge(local.tags, {
    Name = "/aws/lambda/${local.pii_hydration_function_name}"
  })
}

resource "aws_cloudwatch_log_group" "query_prep" {
  name              = "/aws/lambda/${local.query_prep_function_name}"
  retention_in_days = var.log_retention_days
  kms_key_id        = var.kms_key_arn

  tags = merge(local.tags, {
    Name = "/aws/lambda/${local.query_prep_function_name}"
  })
}

resource "aws_cloudwatch_log_group" "retrieve" {
  name              = "/aws/lambda/${local.retrieve_function_name}"
  retention_in_days = var.log_retention_days
  kms_key_id        = var.kms_key_arn

  tags = merge(local.tags, {
    Name = "/aws/lambda/${local.retrieve_function_name}"
  })
}

resource "aws_cloudwatch_log_group" "context_builder" {
  name              = "/aws/lambda/${local.context_builder_function_name}"
  retention_in_days = var.log_retention_days
  kms_key_id        = var.kms_key_arn

  tags = merge(local.tags, {
    Name = "/aws/lambda/${local.context_builder_function_name}"
  })
}

resource "aws_lambda_function" "bff" {
  function_name = local.bff_function_name
  description   = "Question, feedback and citation routes (${var.env})"
  role          = aws_iam_role.bff.arn
  handler       = "rag.bff.main.lambda_handler"
  runtime       = "python3.12"
  timeout       = 30
  memory_size   = 512
  publish       = false

  filename         = var.lambda_package_path
  source_code_hash = try(filebase64sha256(var.lambda_package_path), null)
  layers           = [aws_lambda_layer_version.runtime.arn]

  environment {
    variables = merge(local.pipeline_common_env, {
      QUESTIONS_TABLE                = var.questions_table_name
      QUOTA_TABLE                    = var.quota_table_name
      FEEDBACK_TABLE                 = var.feedback_table_name
      CHUNKS_TABLE                   = var.chunks_table_name
      PII_HYDRATION_QUEUE_URL        = var.pii_hydration_queue_url
      PII_HYDRATION_AUDIENCE         = "rag-pii-hydration"
      QUESTION_STREAM_PATH           = "/stream"
      QUESTION_RECORD_TTL_SECONDS    = tostring(var.question_record_ttl_seconds)
      QUOTA_USER_CAPACITY            = tostring(var.quota_user_capacity)
      QUOTA_USER_REFILL_PER_SECOND   = tostring(var.quota_user_refill_per_second)
      QUOTA_TENANT_CAPACITY          = tostring(var.quota_tenant_capacity)
      QUOTA_TENANT_REFILL_PER_SECOND = tostring(var.quota_tenant_refill_per_second)
      QUOTA_RESERVE_TOKENS           = tostring(var.quota_reserve_tokens)
      OIDC_CLIENT_ID                 = "rag-bff"
      OIDC_CLIENT_SECRET             = var.bff_client_secret
      KEYCLOAK_ADMIN                 = var.keycloak_admin
      KEYCLOAK_ADMIN_PASSWORD        = var.keycloak_admin_password
      ENTITLEMENT_CACHE_SECONDS      = "60"
      CORS_ALLOW_ORIGIN              = var.cors_allow_origin
      OTEL_SERVICE_NAME              = "rag-bff"
    })
  }

  dynamic "vpc_config" {
    for_each = var.env == "prod" && length(var.lambda_subnet_ids) > 0 ? [1] : []

    content {
      subnet_ids         = var.lambda_subnet_ids
      security_group_ids = [aws_security_group.bff.id]
    }
  }

  depends_on = [
    aws_cloudwatch_log_group.bff,
    aws_iam_role_policy_attachment.bff,
  ]

  tags = merge(local.tags, {
    Name = local.bff_function_name
  })
}

resource "aws_lambda_function" "pii_hydration" {
  function_name = local.pii_hydration_function_name
  description   = "Detects and tokenises PII before query preparation (${var.env})"
  role          = aws_iam_role.pii_hydration.arn
  handler       = "rag.pii_hydration.main.lambda_handler"
  runtime       = "python3.12"
  timeout       = 60
  memory_size   = 512
  publish       = false

  filename         = var.lambda_package_path
  source_code_hash = try(filebase64sha256(var.lambda_package_path), null)
  layers           = [aws_lambda_layer_version.runtime.arn]

  environment {
    variables = merge(local.pipeline_common_env, {
      QUERY_PREP_QUEUE_URL   = var.query_prep_queue_url
      PII_HYDRATION_AUDIENCE = "rag-pii-hydration"
      QUERY_PREP_AUDIENCE    = "rag-query-prep"
      NER_URL                = var.ner_url
      NER_TIMEOUT_SECONDS    = tostring(var.ner_timeout_seconds)
      PII_MAP_TABLE          = var.pii_map_table_name
      PII_KEY_ALIAS          = var.pii_key_alias
      OIDC_CLIENT_ID         = "rag-pii-hydration"
      OIDC_CLIENT_SECRET     = var.pii_hydration_client_secret
      OIDC_AZP_ALLOWLIST     = "rag-bff"
      OTEL_SERVICE_NAME      = "rag-pii-hydration"
    })
  }

  dynamic "vpc_config" {
    for_each = var.env == "prod" && length(var.lambda_subnet_ids) > 0 ? [1] : []

    content {
      subnet_ids         = var.lambda_subnet_ids
      security_group_ids = [aws_security_group.pii_hydration.id]
    }
  }

  depends_on = [
    aws_cloudwatch_log_group.pii_hydration,
    aws_iam_role_policy_attachment.pii_hydration,
  ]

  tags = merge(local.tags, {
    Name = local.pii_hydration_function_name
  })
}

resource "aws_lambda_function" "query_prep" {
  function_name = local.query_prep_function_name
  description   = "Guards, expands and classifies the redacted query (${var.env})"
  role          = aws_iam_role.query_prep.arn
  handler       = "rag.query_prep.main.lambda_handler"
  runtime       = "python3.12"
  timeout       = 30
  memory_size   = 512
  publish       = false

  filename         = var.lambda_package_path
  source_code_hash = try(filebase64sha256(var.lambda_package_path), null)
  layers           = [aws_lambda_layer_version.runtime.arn]

  environment {
    variables = merge(local.pipeline_common_env, {
      RETRIEVE_QUEUE_URL        = var.retrieve_queue_url
      QUERY_PREP_AUDIENCE       = "rag-query-prep"
      RETRIEVE_AUDIENCE         = "rag-retrieve"
      QUERY_PREP_TIER_THRESHOLD = "0.6"
      GLOSSARY_TABLE            = var.glossary_table_name
      GLOSSARY_VERSION          = tostring(var.glossary_version)
      GLOSSARY_CACHE_SECONDS    = tostring(var.glossary_cache_seconds)
      CLASSIFIER_MODEL_BUCKET   = var.classifier_model_bucket
      CLASSIFIER_MODEL_PREFIX   = var.classifier_model_prefix
      OIDC_CLIENT_ID            = "rag-query-prep"
      OIDC_CLIENT_SECRET        = var.query_prep_client_secret
      OIDC_AZP_ALLOWLIST        = "rag-pii-hydration"
      OTEL_SERVICE_NAME         = "rag-query-prep"
    })
  }

  dynamic "vpc_config" {
    for_each = var.env == "prod" && length(var.lambda_subnet_ids) > 0 ? [1] : []

    content {
      subnet_ids         = var.lambda_subnet_ids
      security_group_ids = [aws_security_group.query_prep.id]
    }
  }

  depends_on = [
    aws_cloudwatch_log_group.query_prep,
    aws_iam_role_policy_attachment.query_prep,
  ]

  tags = merge(local.tags, {
    Name = local.query_prep_function_name
  })
}

resource "aws_lambda_function" "retrieve" {
  function_name = local.retrieve_function_name
  description   = "Hybrid BM25 and dense retrieval with identical filters (${var.env})"
  role          = aws_iam_role.retrieve.arn
  handler       = "rag.retrieve_rerank.main.lambda_handler"
  runtime       = "python3.12"
  timeout       = 60
  memory_size   = 1024
  publish       = false

  filename         = var.lambda_package_path
  source_code_hash = try(filebase64sha256(var.lambda_package_path), null)
  layers           = [aws_lambda_layer_version.runtime.arn]

  environment {
    variables = merge(local.pipeline_common_env, {
      CONTEXT_BUILDER_QUEUE_URL    = var.context_builder_queue_url
      RETRIEVE_AUDIENCE            = "rag-retrieve"
      CONTEXT_BUILDER_AUDIENCE     = "rag-context-builder"
      RETRIEVE_TOP_N               = "5"
      ENTITY_BOOST                 = "0.01"
      OPENSEARCH_URL               = var.opensearch_url
      CHUNKS_INDEX_ALIAS           = "rag-chunks"
      OPENSEARCH_TIMEOUT_SECONDS   = "10"
      EMBEDDING_MODEL              = var.embedding_model
      EMBEDDING_BASE_URL           = var.embedding_base_url
      EMBEDDING_API_KEY            = var.embedding_api_key
      EMBEDDING_TIMEOUT_SECONDS    = tostring(var.embedding_timeout_seconds)
      EMBEDDING_COST_PER_1K_TOKENS = tostring(var.embedding_cost_per_1k_tokens)
      OPENSEARCH_KNN_EF_SEARCH     = tostring(var.opensearch_knn_ef_search)
      OPENSEARCH_QUERY_TIMEOUT_MS  = tostring(var.opensearch_query_timeout_ms)
      RETRIEVAL_DENSE_ONLY         = tostring(var.retrieval_dense_only)
      RERANK_PROVIDER              = local.rerank_provider
      RERANK_URL                   = local.rerank_url
      RERANK_MODEL                 = local.rerank_model
      RERANK_BEDROCK_MODEL_ARN     = var.rerank_bedrock_model_arn
      RERANK_TIMEOUT_MS            = tostring(local.rerank_timeout_ms)
      LLM_MODE                     = var.llm_mode
      LLM_BASE_URL                 = var.llm_base_url
      LLM_API_KEY                  = var.llm_api_key
      LLM_MODEL                    = var.llm_model
      LLM_TIMEOUT_SECONDS          = tostring(var.llm_timeout_seconds)
      OIDC_CLIENT_ID               = "rag-retrieve"
      OIDC_CLIENT_SECRET           = var.retrieve_client_secret
      OIDC_AZP_ALLOWLIST           = "rag-query-prep"
      OTEL_SERVICE_NAME            = "rag-retrieve"
    })
  }

  dynamic "vpc_config" {
    for_each = var.env == "prod" && length(local.retrieve_subnet_ids) > 0 ? [1] : []

    content {
      subnet_ids         = local.retrieve_subnet_ids
      security_group_ids = [aws_security_group.retrieve.id]
    }
  }

  depends_on = [
    aws_cloudwatch_log_group.retrieve,
    aws_iam_role_policy_attachment.retrieve,
  ]

  tags = merge(local.tags, {
    Name = local.retrieve_function_name
  })
}

resource "aws_lambda_function" "context_builder" {
  function_name = local.context_builder_function_name
  description   = "Builds the budgeted, numbered passage prompt (${var.env})"
  role          = aws_iam_role.context_builder.arn
  handler       = "rag.context_builder.main.lambda_handler"
  runtime       = "python3.12"
  timeout       = 60
  memory_size   = 1024
  publish       = false

  filename         = var.lambda_package_path
  source_code_hash = try(filebase64sha256(var.lambda_package_path), null)
  layers           = [aws_lambda_layer_version.runtime.arn]

  environment {
    variables = merge(local.pipeline_common_env, {
      ANSWER_QUEUE_URL         = var.answer_queue_url
      CONTEXT_BUILDER_AUDIENCE = "rag-context-builder"
      ANSWER_AUDIENCE          = "rag-answer"
      PROMPT_BUDGET_TOKENS     = tostring(var.prompt_budget_tokens)
      PRIVATE_TENANT           = tostring(var.private_tenant)
      CHUNKS_TABLE             = var.chunks_table_name
      PII_MAP_TABLE            = var.pii_map_table_name
      PII_KEY_ALIAS            = var.pii_key_alias
      OIDC_CLIENT_ID           = "rag-context-builder"
      OIDC_CLIENT_SECRET       = var.context_builder_client_secret
      OIDC_AZP_ALLOWLIST       = "rag-retrieve"
      OTEL_SERVICE_NAME        = "rag-context-builder"
    })
  }

  dynamic "vpc_config" {
    for_each = var.env == "prod" && length(var.lambda_subnet_ids) > 0 ? [1] : []

    content {
      subnet_ids         = var.lambda_subnet_ids
      security_group_ids = [aws_security_group.context_builder.id]
    }
  }

  depends_on = [
    aws_cloudwatch_log_group.context_builder,
    aws_iam_role_policy_attachment.context_builder,
  ]

  tags = merge(local.tags, {
    Name = local.context_builder_function_name
  })
}

resource "aws_lambda_permission" "bff_api" {
  statement_id  = "AllowApiGatewayInvokeBff"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.bff.function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_api_gateway_rest_api.this.execution_arn}/*"
}
