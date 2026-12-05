locals {
  orchestrator_function_name = "${var.name_prefix}-orchestrator-${var.env}"
  pdf_function_name          = "${var.name_prefix}-pdf-worker-${var.env}"
  pii_function_name          = "${var.name_prefix}-pii-worker-${var.env}"
  temp_reg_function_name     = "${var.name_prefix}-temp-reg-worker-${var.env}"
}

resource "aws_lambda_layer_version" "runtime" {
  layer_name          = "${var.name_prefix}-ingestion-runtime-${var.env}"
  description         = "Third-party runtime dependencies for the ingestion workers (${var.env})"
  filename            = var.lambda_layer_path
  source_code_hash    = try(filebase64sha256(var.lambda_layer_path), null)
  compatible_runtimes = ["python3.12"]
  skip_destroy        = true

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_cloudwatch_log_group" "orchestrator" {
  name              = "/aws/lambda/${local.orchestrator_function_name}"
  retention_in_days = var.log_retention_days
  kms_key_id        = var.kms_key_arn

  tags = merge(local.tags, {
    Name = "/aws/lambda/${local.orchestrator_function_name}"
  })
}

resource "aws_cloudwatch_log_group" "pdf" {
  name              = "/aws/lambda/${local.pdf_function_name}"
  retention_in_days = var.log_retention_days
  kms_key_id        = var.kms_key_arn

  tags = merge(local.tags, {
    Name = "/aws/lambda/${local.pdf_function_name}"
  })
}

resource "aws_cloudwatch_log_group" "pii" {
  name              = "/aws/lambda/${local.pii_function_name}"
  retention_in_days = var.log_retention_days
  kms_key_id        = var.kms_key_arn

  tags = merge(local.tags, {
    Name = "/aws/lambda/${local.pii_function_name}"
  })
}

resource "aws_cloudwatch_log_group" "temp_reg" {
  name              = "/aws/lambda/${local.temp_reg_function_name}"
  retention_in_days = var.log_retention_days
  kms_key_id        = var.kms_key_arn

  tags = merge(local.tags, {
    Name = "/aws/lambda/${local.temp_reg_function_name}"
  })
}

locals {
  common_environment = {
    LOG_LEVEL                   = "INFO"
    ENV                         = var.env
    APP_ENV                     = var.env
    AWS_ENDPOINT_URL            = var.aws_endpoint_url
    AWS_ACCESS_KEY_ID           = "test"
    AWS_SECRET_ACCESS_KEY       = "test"
    AWS_S3_ADDRESSING_STYLE     = "path"
    AWS_REGION                  = var.aws_region
    AWS_DEFAULT_REGION          = var.aws_region
    OTEL_EXPORTER_OTLP_ENDPOINT = var.otel_endpoint
    OTEL_EXPORTER_OTLP_PROTOCOL = "grpc"
    OTEL_EXPORTER_OTLP_INSECURE = "true"
    OTEL_TRACES_ENABLED         = "true"
    OTEL_METRICS_ENABLED        = "true"
  }

  pii_worker_environment = merge(local.common_environment, {
    TEMP_CHUNKS_BUCKET     = aws_s3_bucket.temp_chunks.id
    ORCHESTRATOR_QUEUE_URL = aws_sqs_queue.workflow["orchestrator"].id
    AUDIT_BUCKET           = var.audit_bucket
    NER_URL                = var.ner_url
    NER_TIMEOUT_SECONDS    = tostring(var.ner_timeout_seconds)
    PII_MAP_TABLE          = aws_dynamodb_table.pii_map.name
    PII_KEY_ALIAS          = var.pii_key_alias
    OTEL_SERVICE_NAME      = "rag-pii-worker"
  })
}

resource "aws_lambda_function" "orchestrator" {
  function_name = local.orchestrator_function_name
  description   = "Processing orchestrator consuming rag-orchestrator.fifo (${var.env})"
  role          = aws_iam_role.orchestrator.arn
  handler       = "rag.orchestrator.main.lambda_handler"
  runtime       = "python3.12"
  timeout       = 30
  memory_size   = 512
  publish       = false

  filename         = var.lambda_package_path
  source_code_hash = try(filebase64sha256(var.lambda_package_path), null)
  layers           = [aws_lambda_layer_version.runtime.arn]

  environment {
    variables = merge(local.common_environment, {
      TEMP_META_TABLE    = aws_dynamodb_table.temp_meta.name
      TEMP_META_TTL_DAYS = tostring(var.temp_meta_ttl_days)
      QUARANTINE_BUCKET  = aws_s3_bucket.quarantine.id
      DOCUMENTS_TABLE    = var.documents_table
      RAW_DOCS_BUCKET    = var.raw_docs_bucket
      AUDIT_BUCKET       = var.audit_bucket
      PDF_QUEUE_URL      = aws_sqs_queue.workflow["pdf"].id
      PII_QUEUE_URL      = aws_sqs_queue.workflow["pii"].id
      TEMP_REG_QUEUE_URL = aws_sqs_queue.workflow["temp_reg"].id
      OTEL_SERVICE_NAME  = "rag-orchestrator"
    })
  }

  dynamic "vpc_config" {
    for_each = var.env == "prod" && length(var.lambda_subnet_ids) > 0 ? [1] : []

    content {
      subnet_ids         = var.lambda_subnet_ids
      security_group_ids = [aws_security_group.worker.id]
    }
  }

  depends_on = [
    aws_cloudwatch_log_group.orchestrator,
    aws_iam_role_policy_attachment.orchestrator,
  ]

  tags = merge(local.tags, {
    Name = local.orchestrator_function_name
  })
}

resource "aws_lambda_function" "pdf" {
  function_name = local.pdf_function_name
  description   = "PDF extraction worker consuming rag-pdf.fifo (${var.env})"
  role          = aws_iam_role.pdf.arn
  handler       = "rag.pdf_worker.main.lambda_handler"
  runtime       = "python3.12"
  timeout       = 60
  memory_size   = 1024
  publish       = false

  filename         = var.lambda_package_path
  source_code_hash = try(filebase64sha256(var.lambda_package_path), null)
  layers           = [aws_lambda_layer_version.runtime.arn]

  # MiniStack extracts layers outside /opt, so locally the first cl100k_base
  # load downloads into the cache path; the prod function reads the pre-seeded
  # cache from the layer and never needs egress.
  environment {
    variables = merge(local.common_environment, {
      RAW_DOCS_BUCKET        = var.raw_docs_bucket
      TEMP_CHUNKS_BUCKET     = aws_s3_bucket.temp_chunks.id
      ORCHESTRATOR_QUEUE_URL = aws_sqs_queue.workflow["orchestrator"].id
      TIKTOKEN_CACHE_DIR     = "/opt/tiktoken-cache"
      OTEL_SERVICE_NAME      = "rag-pdf-worker"
    })
  }

  dynamic "vpc_config" {
    for_each = var.env == "prod" && length(var.lambda_subnet_ids) > 0 ? [1] : []

    content {
      subnet_ids         = var.lambda_subnet_ids
      security_group_ids = [aws_security_group.worker.id]
    }
  }

  depends_on = [
    aws_cloudwatch_log_group.pdf,
    aws_iam_role_policy_attachment.pdf,
  ]

  tags = merge(local.tags, {
    Name = local.pdf_function_name
  })
}

resource "aws_lambda_function" "pii" {
  function_name = local.pii_function_name
  description   = "PII redaction worker consuming rag-pii.fifo (${var.env})"
  role          = aws_iam_role.pii.arn
  handler       = "rag.pii_worker.main.lambda_handler"
  runtime       = "python3.12"
  timeout       = 60
  memory_size   = 512
  publish       = false

  filename         = var.lambda_package_path
  source_code_hash = try(filebase64sha256(var.lambda_package_path), null)
  layers           = [aws_lambda_layer_version.runtime.arn]

  environment {
    variables = local.pii_worker_environment
  }

  dynamic "vpc_config" {
    for_each = var.env == "prod" && length(var.lambda_subnet_ids) > 0 ? [1] : []

    content {
      subnet_ids         = var.lambda_subnet_ids
      security_group_ids = [aws_security_group.worker.id]
    }
  }

  depends_on = [
    aws_cloudwatch_log_group.pii,
    aws_iam_role_policy_attachment.pii,
  ]

  tags = merge(local.tags, {
    Name = local.pii_function_name
  })
}

resource "aws_lambda_function" "temp_reg" {
  function_name = local.temp_reg_function_name
  description   = "Promotion worker consuming rag-temp-reg.fifo (${var.env})"
  role          = aws_iam_role.temp_reg.arn
  handler       = "rag.temp_reg_worker.main.lambda_handler"
  runtime       = "python3.12"
  timeout       = 60
  memory_size   = 512
  publish       = false

  filename         = var.lambda_package_path
  source_code_hash = try(filebase64sha256(var.lambda_package_path), null)
  layers           = [aws_lambda_layer_version.runtime.arn]

  environment {
    variables = merge(local.common_environment, {
      DOCUMENTS_TABLE        = var.documents_table
      TEMP_CHUNKS_BUCKET     = aws_s3_bucket.temp_chunks.id
      PROCESSED_BUCKET       = aws_s3_bucket.processed.id
      AUDIT_BUCKET           = var.audit_bucket
      ORCHESTRATOR_QUEUE_URL = aws_sqs_queue.workflow["orchestrator"].id
      PROCESSED_EVENT_BUS    = ""
      OTEL_SERVICE_NAME      = "rag-temp-reg-worker"
    })
  }

  dynamic "vpc_config" {
    for_each = var.env == "prod" && length(var.lambda_subnet_ids) > 0 ? [1] : []

    content {
      subnet_ids         = var.lambda_subnet_ids
      security_group_ids = [aws_security_group.worker.id]
    }
  }

  depends_on = [
    aws_cloudwatch_log_group.temp_reg,
    aws_iam_role_policy_attachment.temp_reg,
  ]

  tags = merge(local.tags, {
    Name = local.temp_reg_function_name
  })
}

resource "aws_lambda_event_source_mapping" "orchestrator" {
  event_source_arn        = aws_sqs_queue.workflow["orchestrator"].arn
  function_name           = aws_lambda_function.orchestrator.arn
  enabled                 = true
  batch_size              = 1
  function_response_types = ["ReportBatchItemFailures"]

  depends_on = [aws_iam_role_policy_attachment.orchestrator]
}

resource "aws_lambda_event_source_mapping" "pdf" {
  event_source_arn        = aws_sqs_queue.workflow["pdf"].arn
  function_name           = aws_lambda_function.pdf.arn
  enabled                 = true
  batch_size              = 1
  function_response_types = ["ReportBatchItemFailures"]

  depends_on = [aws_iam_role_policy_attachment.pdf]
}

resource "aws_lambda_event_source_mapping" "pii" {
  count = var.emulator ? 1 : 0

  event_source_arn        = aws_sqs_queue.workflow["pii"].arn
  function_name           = aws_lambda_function.pii.arn
  enabled                 = true
  batch_size              = 1
  function_response_types = ["ReportBatchItemFailures"]

  depends_on = [aws_iam_role_policy_attachment.pii]
}

resource "aws_lambda_event_source_mapping" "temp_reg" {
  event_source_arn        = aws_sqs_queue.workflow["temp_reg"].arn
  function_name           = aws_lambda_function.temp_reg.arn
  enabled                 = true
  batch_size              = 1
  function_response_types = ["ReportBatchItemFailures"]

  depends_on = [aws_iam_role_policy_attachment.temp_reg]
}
