locals {
  file_service_function_name = "${var.name_prefix}-file-service-${var.env}"
  authorizer_function_name   = "${var.name_prefix}-authorizer-${var.env}"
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
