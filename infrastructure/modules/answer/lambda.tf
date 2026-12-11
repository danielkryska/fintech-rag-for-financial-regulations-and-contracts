locals {
  answer_common_env = {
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
    OTEL_SERVICE_NAME           = "rag-answer"
    AUDIT_BUCKET                = var.audit_bucket
    QUESTIONS_TABLE             = var.questions_table
    QUOTA_TABLE                 = var.quota_table
    ANSWER_AUDIENCE             = var.answer_audience
    OIDC_ISSUER                 = var.oidc_issuer
    OIDC_JWKS_URL               = var.oidc_jwks_url
    OIDC_TOKEN_URL              = var.oidc_token_url
    OIDC_CLIENT_ID              = "rag-answer"
    OIDC_CLIENT_SECRET          = var.answer_client_secret
    OIDC_AZP_ALLOWLIST          = "rag-context-builder"
    OIDC_JWKS_CACHE_SECONDS     = tostring(var.oidc_jwks_cache_seconds)
    LLM_MODE                    = var.llm_mode
    LLM_BASE_URL                = var.llm_base_url
    LLM_API_KEY                 = var.llm_api_key
    LLM_MODEL                   = var.llm_model
    LLM_LOW_MODEL               = var.llm_low_model
    LLM_TIMEOUT_SECONDS         = tostring(var.llm_timeout_seconds)
    NLI_VERIFY_ENABLED          = tostring(var.nli_verify_enabled)
    CLASSIFIER_MODEL_BUCKET     = var.classifier_model_bucket
    CLASSIFIER_MODEL_PREFIX     = var.classifier_model_prefix
    LLM_COST_IN_PER_1K          = tostring(var.llm_cost_in_per_1k)
    LLM_COST_OUT_PER_1K         = tostring(var.llm_cost_out_per_1k)
    ANSWER_PROMPT_VERSION       = var.answer_prompt_version
    VALKEY_URL                  = local.resolved_valkey_url
    ANSWER_STREAM_MAXLEN        = tostring(var.answer_stream_maxlen)
    ANSWER_STREAM_TTL_SECONDS   = tostring(var.answer_stream_ttl_seconds)
    CANCEL_TTL_SECONDS          = tostring(var.cancel_ttl_seconds)
  }
}

resource "aws_lambda_layer_version" "runtime" {
  layer_name          = "${var.name_prefix}-answer-runtime-${var.env}"
  description         = "Third-party runtime dependencies for the answer worker (${var.env})"
  filename            = var.lambda_layer_path
  source_code_hash    = try(filebase64sha256(var.lambda_layer_path), null)
  compatible_runtimes = ["python3.12"]
  skip_destroy        = true

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_lambda_function" "answer" {
  function_name = local.answer_function_name
  description   = "Streams cited answers that the context builder requested (${var.env})"
  role          = aws_iam_role.answer.arn
  handler       = "rag.answer_worker.main.lambda_handler"
  runtime       = "python3.12"
  timeout       = 300
  memory_size   = 1024
  publish       = false

  filename         = var.lambda_package_path
  source_code_hash = try(filebase64sha256(var.lambda_package_path), null)
  layers           = [aws_lambda_layer_version.runtime.arn]

  environment {
    variables = local.answer_common_env
  }

  dynamic "vpc_config" {
    for_each = var.env == "prod" && length(local.answer_subnet_ids) > 0 ? [1] : []

    content {
      subnet_ids         = local.answer_subnet_ids
      security_group_ids = [aws_security_group.answer.id]
    }
  }

  depends_on = [
    aws_cloudwatch_log_group.answer,
    aws_iam_role_policy_attachment.answer,
  ]

  tags = merge(local.tags, {
    Name = local.answer_function_name
  })
}

locals {
  consumer_bindings = merge(
    {
      for key, arn in var.upstream_function_arns : key => {
        queue    = aws_sqs_queue.pipeline[key].arn
        function = arn
      }
    },
    {
      answer = {
        queue    = aws_sqs_queue.pipeline["answer"].arn
        function = aws_lambda_function.answer.arn
      }
    },
  )
}

resource "aws_lambda_event_source_mapping" "pipeline" {
  for_each = local.consumer_bindings

  event_source_arn        = each.value.queue
  function_name           = each.value.function
  enabled                 = true
  batch_size              = 1
  function_response_types = ["ReportBatchItemFailures"]

  depends_on = [aws_iam_role_policy_attachment.answer]
}
