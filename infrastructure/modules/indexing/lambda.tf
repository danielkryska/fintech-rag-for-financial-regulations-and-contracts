locals {
  coordinator_function_name  = "${var.name_prefix}-indexing-coordinator-${var.env}"
  embedding_function_name    = "${var.name_prefix}-embedding-worker-${var.env}"
  index_writer_function_name = "${var.name_prefix}-index-writer-${var.env}"

  embedding_model = coalesce(
    var.embedding_model == "" ? null : var.embedding_model,
    var.env == "prod" ? "amazon.titan-embed-text-v2:0" : "bge-m3",
  )
  index_replicas = var.index_number_of_replicas != null ? var.index_number_of_replicas : (var.env == "prod" ? 2 : 0)
  opensearch_url = var.emulator ? var.opensearch_url : "https://${aws_opensearch_domain.chunks[0].endpoint}"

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
}

resource "aws_lambda_layer_version" "runtime" {
  layer_name          = "${var.name_prefix}-indexing-runtime-${var.env}"
  description         = "Third-party runtime dependencies for the indexing workers (${var.env})"
  filename            = var.lambda_layer_path
  source_code_hash    = try(filebase64sha256(var.lambda_layer_path), null)
  compatible_runtimes = ["python3.12"]
  skip_destroy        = true

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_lambda_function" "coordinator" {
  function_name = local.coordinator_function_name
  description   = "Indexing coordinator consuming rag-indexing (${var.env})"
  role          = aws_iam_role.coordinator.arn
  handler       = "rag.indexing_coordinator.main.lambda_handler"
  runtime       = "python3.12"
  timeout       = 60
  memory_size   = 512
  publish       = false

  filename         = var.lambda_package_path
  source_code_hash = try(filebase64sha256(var.lambda_package_path), null)
  layers           = [aws_lambda_layer_version.runtime.arn]

  environment {
    variables = merge(local.common_environment, {
      PROCESSED_BUCKET    = var.processed_bucket
      DOCUMENTS_TABLE     = var.documents_table
      EMBEDDING_QUEUE_URL = aws_sqs_queue.embedding.id
      EMBEDDING_MODEL     = local.embedding_model
      OTEL_SERVICE_NAME   = "rag-indexing-coordinator"
    })
  }

  dynamic "vpc_config" {
    for_each = var.env == "prod" && length(var.lambda_subnet_ids) > 0 ? [1] : []

    content {
      subnet_ids         = var.lambda_subnet_ids
      security_group_ids = [aws_security_group.coordinator.id]
    }
  }

  depends_on = [
    aws_cloudwatch_log_group.coordinator,
    aws_iam_role_policy_attachment.coordinator,
  ]

  tags = merge(local.tags, {
    Name = local.coordinator_function_name
  })
}

resource "aws_lambda_function" "embedding" {
  function_name = local.embedding_function_name
  description   = "Embedding worker consuming rag-embedding.fifo (${var.env})"
  role          = aws_iam_role.embedding.arn
  handler       = "rag.embedding_worker.main.lambda_handler"
  runtime       = "python3.12"
  timeout       = 60
  memory_size   = 1024
  publish       = false

  filename         = var.lambda_package_path
  source_code_hash = try(filebase64sha256(var.lambda_package_path), null)
  layers           = [aws_lambda_layer_version.runtime.arn]

  environment {
    variables = merge(local.common_environment, {
      PROCESSED_BUCKET             = var.processed_bucket
      CHUNKS_TABLE                 = aws_dynamodb_table.chunks.name
      INDEX_WRITER_QUEUE_URL       = aws_sqs_queue.index_writer.id
      EMBEDDING_MODEL              = local.embedding_model
      EMBEDDING_BASE_URL           = var.embedding_base_url
      EMBEDDING_API_KEY            = var.embedding_api_key
      EMBEDDING_TIMEOUT_SECONDS    = tostring(var.embedding_timeout_seconds)
      EMBEDDING_COST_PER_1K_TOKENS = tostring(var.embedding_cost_per_1k_tokens)
      OTEL_SERVICE_NAME            = "rag-embedding-worker"
    })
  }

  dynamic "vpc_config" {
    for_each = var.env == "prod" && length(var.lambda_subnet_ids) > 0 ? [1] : []

    content {
      subnet_ids         = var.lambda_subnet_ids
      security_group_ids = [aws_security_group.embedding.id]
    }
  }

  depends_on = [
    aws_cloudwatch_log_group.embedding,
    aws_iam_role_policy_attachment.embedding,
  ]

  tags = merge(local.tags, {
    Name = local.embedding_function_name
  })
}

resource "aws_lambda_function" "index_writer" {
  function_name = local.index_writer_function_name
  description   = "Index writer consuming rag-index-writer.fifo (${var.env})"
  role          = aws_iam_role.index_writer.arn
  handler       = "rag.index_writer.main.lambda_handler"
  runtime       = "python3.12"
  timeout       = 120
  memory_size   = 1024
  publish       = false

  filename         = var.lambda_package_path
  source_code_hash = try(filebase64sha256(var.lambda_package_path), null)
  layers           = [aws_lambda_layer_version.runtime.arn]

  environment {
    variables = merge(local.common_environment, {
      PROCESSED_BUCKET                 = var.processed_bucket
      CHUNKS_TABLE                     = aws_dynamodb_table.chunks.name
      DOCUMENTS_TABLE                  = var.documents_table
      EMBEDDING_MODEL                  = local.embedding_model
      OPENSEARCH_URL                   = local.opensearch_url
      CHUNKS_INDEX_ALIAS               = var.chunks_index_alias
      CHUNKS_INDEX_WRITE_ALIAS         = var.chunks_index_write_alias
      CHUNKS_INDEX_VERSION             = tostring(var.chunks_index_version)
      INDEX_TEMPLATE_PATH              = var.index_template_path
      INDEX_NUMBER_OF_REPLICAS         = tostring(local.index_replicas)
      INDEX_OLD_VERSION_RETENTION_DAYS = tostring(var.index_old_version_retention_days)
      OPENSEARCH_TIMEOUT_SECONDS       = tostring(var.opensearch_timeout_seconds)
      OTEL_SERVICE_NAME                = "rag-index-writer"
    })
  }

  dynamic "vpc_config" {
    for_each = var.env == "prod" && length(var.lambda_subnet_ids) > 0 ? [1] : []

    content {
      subnet_ids         = var.lambda_subnet_ids
      security_group_ids = [aws_security_group.index_writer.id]
    }
  }

  depends_on = [
    aws_cloudwatch_log_group.index_writer,
    aws_iam_role_policy_attachment.index_writer,
  ]

  tags = merge(local.tags, {
    Name = local.index_writer_function_name
  })
}

resource "aws_lambda_event_source_mapping" "coordinator" {
  event_source_arn        = aws_sqs_queue.indexing.arn
  function_name           = aws_lambda_function.coordinator.arn
  enabled                 = true
  batch_size              = 1
  function_response_types = ["ReportBatchItemFailures"]

  depends_on = [aws_iam_role_policy_attachment.coordinator]
}

resource "aws_lambda_event_source_mapping" "embedding" {
  event_source_arn        = aws_sqs_queue.embedding.arn
  function_name           = aws_lambda_function.embedding.arn
  enabled                 = true
  batch_size              = 1
  function_response_types = ["ReportBatchItemFailures"]

  depends_on = [aws_iam_role_policy_attachment.embedding]
}

resource "aws_lambda_event_source_mapping" "index_writer" {
  event_source_arn        = aws_sqs_queue.index_writer.arn
  function_name           = aws_lambda_function.index_writer.arn
  enabled                 = true
  batch_size              = 1
  function_response_types = ["ReportBatchItemFailures"]

  depends_on = [aws_iam_role_policy_attachment.index_writer]
}
