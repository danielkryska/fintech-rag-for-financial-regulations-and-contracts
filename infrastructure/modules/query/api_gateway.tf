locals {
  api_name   = "${var.name_prefix}-api-${var.env}"
  stage_name = var.env

  private_api = var.env == "prod"

  cors_allow_headers = "Authorization,Content-Type,X-Amz-Date,X-Amz-Security-Token,X-Api-Key"
  cors_max_age       = "600"

  route_resources = {
    health = {
      path_part = "health"
      parent    = null
    }
    documents = {
      path_part = "documents"
      parent    = null
    }
    document = {
      path_part = "{docId}"
      parent    = "documents"
    }
    retry = {
      path_part = "retry"
      parent    = "document"
    }
    questions = {
      path_part = "questions"
      parent    = null
    }
    feedback = {
      path_part = "feedback"
      parent    = null
    }
    chunks = {
      path_part = "chunks"
      parent    = null
    }
    chunk = {
      path_part = "{chunkId}"
      parent    = "chunks"
    }
  }

  nested_parent = "document"

  route_methods = {
    "health/GET" = {
      resource = "health"
      method   = "GET"
      auth     = false
      target   = "file"
    }
    "documents/GET" = {
      resource = "documents"
      method   = "GET"
      auth     = true
      target   = "file"
    }
    "documents/POST" = {
      resource = "documents"
      method   = "POST"
      auth     = true
      target   = "file"
    }
    "document/GET" = {
      resource = "document"
      method   = "GET"
      auth     = true
      target   = "file"
    }
    "document/PATCH" = {
      resource = "document"
      method   = "PATCH"
      auth     = true
      target   = "file"
    }
    "document/DELETE" = {
      resource = "document"
      method   = "DELETE"
      auth     = true
      target   = "file"
    }
    "retry/POST" = {
      resource = "retry"
      method   = "POST"
      auth     = true
      target   = "file"
    }
    "questions/POST" = {
      resource = "questions"
      method   = "POST"
      auth     = true
      target   = "bff"
    }
    "feedback/POST" = {
      resource = "feedback"
      method   = "POST"
      auth     = true
      target   = "bff"
    }
    "chunk/GET" = {
      resource = "chunk"
      method   = "GET"
      auth     = true
      target   = "bff"
    }
  }

  cors_allow_methods = {
    for resource in keys(local.route_resources) : resource => join(",", concat(
      [for method in values(local.route_methods) : method.method if method.resource == resource],
      ["OPTIONS"],
    ))
  }

  options_methods = {
    for resource in keys(local.route_resources) :
    "${resource}/OPTIONS" => {
      resource = resource
      method   = "OPTIONS"
      auth     = false
    }
  }

  methods            = merge(local.route_methods, local.options_methods)
  proxy_file_methods = { for key, value in local.route_methods : key => value if value.auth && value.target == "file" }
  proxy_bff_methods  = { for key, value in local.route_methods : key => value if value.auth && value.target == "bff" }
  mock_methods = merge(
    { for key, value in local.route_methods : key => value if !value.auth },
    local.options_methods,
  )

  throttle_rate_limit  = var.env == "prod" ? var.prod_throttle_rate_limit : var.local_throttle_rate_limit
  throttle_burst_limit = var.env == "prod" ? var.prod_throttle_burst_limit : var.local_throttle_burst_limit

  cors_gateway_responses = toset([
    "UNAUTHORIZED",
    "ACCESS_DENIED",
    "MISSING_AUTHENTICATION_TOKEN",
  ])

  auth_response_status = {
    UNAUTHORIZED                 = "401"
    ACCESS_DENIED                = "403"
    MISSING_AUTHENTICATION_TOKEN = "403"
  }
}

data "aws_iam_policy_document" "private_api" {
  count = local.private_api ? 1 : 0

  statement {
    sid    = "AllowVpcEndpointInvoke"
    effect = "Allow"

    principals {
      type        = "*"
      identifiers = ["*"]
    }

    actions   = ["execute-api:Invoke"]
    resources = ["execute-api:/*"]

    condition {
      test     = "StringEquals"
      variable = "aws:SourceVpce"
      values   = var.vpc_endpoint_ids
    }
  }
}

resource "aws_api_gateway_rest_api" "this" {
  name        = local.api_name
  description = "RAG files API (${var.env}); private in prod, regional locally"

  endpoint_configuration {
    types            = [local.private_api ? "PRIVATE" : "REGIONAL"]
    vpc_endpoint_ids = local.private_api ? var.vpc_endpoint_ids : null
  }

  # PRIVATE endpoints in prod are reachable only through the execute-api VPC
  # endpoint. MiniStack has no endpoint ids, so the policy is compiled only in
  # prod; locally the endpoint is REGIONAL on localhost.
  policy = local.private_api ? data.aws_iam_policy_document.private_api[0].json : null

  tags = merge(local.tags, {
    Name = local.api_name
  })
}

resource "aws_api_gateway_resource" "top" {
  for_each = { for key, value in local.route_resources : key => value if value.parent == null }

  rest_api_id = aws_api_gateway_rest_api.this.id
  parent_id   = aws_api_gateway_rest_api.this.root_resource_id
  path_part   = each.value.path_part
}

resource "aws_api_gateway_resource" "child" {
  for_each = {
    for key, value in local.route_resources :
    key => value if value.parent != null && value.parent != local.nested_parent
  }

  rest_api_id = aws_api_gateway_rest_api.this.id
  parent_id   = aws_api_gateway_resource.top[each.value.parent].id
  path_part   = each.value.path_part
}

resource "aws_api_gateway_resource" "nested" {
  for_each = { for key, value in local.route_resources : key => value if value.parent == local.nested_parent }

  rest_api_id = aws_api_gateway_rest_api.this.id
  parent_id   = aws_api_gateway_resource.child[each.value.parent].id
  path_part   = each.value.path_part
}

locals {
  resource_ids = merge(
    { for key, resource in aws_api_gateway_resource.top : key => resource.id },
    { for key, resource in aws_api_gateway_resource.child : key => resource.id },
    { for key, resource in aws_api_gateway_resource.nested : key => resource.id },
  )
}

resource "aws_api_gateway_authorizer" "this" {
  name                             = "${var.name_prefix}-authorizer-${var.env}"
  rest_api_id                      = aws_api_gateway_rest_api.this.id
  authorizer_uri                   = aws_lambda_function.authorizer.invoke_arn
  authorizer_result_ttl_in_seconds = 60
  identity_source                  = "method.request.header.Authorization"
  type                             = "REQUEST"

  depends_on = [aws_lambda_permission.authorizer_api]
}

resource "aws_api_gateway_method" "this" {
  for_each = local.methods

  rest_api_id   = aws_api_gateway_rest_api.this.id
  resource_id   = local.resource_ids[each.value.resource]
  http_method   = each.value.method
  authorization = each.value.auth ? "CUSTOM" : "NONE"
  authorizer_id = each.value.auth ? aws_api_gateway_authorizer.this.id : null

  # Authentication is enforced by the REQUEST authorizer, not API keys.
  api_key_required = false
}

resource "aws_api_gateway_integration" "proxy_file" {
  for_each = local.proxy_file_methods

  rest_api_id             = aws_api_gateway_rest_api.this.id
  resource_id             = local.resource_ids[each.value.resource]
  http_method             = aws_api_gateway_method.this[each.key].http_method
  type                    = "AWS_PROXY"
  integration_http_method = "POST"
  uri                     = aws_lambda_function.file_service.invoke_arn
  passthrough_behavior    = "WHEN_NO_MATCH"

  depends_on = [aws_lambda_permission.file_service_api]
}

resource "aws_api_gateway_integration" "proxy_bff" {
  for_each = local.proxy_bff_methods

  rest_api_id             = aws_api_gateway_rest_api.this.id
  resource_id             = local.resource_ids[each.value.resource]
  http_method             = aws_api_gateway_method.this[each.key].http_method
  type                    = "AWS_PROXY"
  integration_http_method = "POST"
  uri                     = aws_lambda_function.bff.invoke_arn
  passthrough_behavior    = "WHEN_NO_MATCH"

  depends_on = [aws_lambda_permission.bff_api]
}

resource "aws_api_gateway_integration" "mock" {
  for_each = local.mock_methods

  rest_api_id = aws_api_gateway_rest_api.this.id
  resource_id = local.resource_ids[each.value.resource]
  http_method = aws_api_gateway_method.this[each.key].http_method
  type        = "MOCK"

  # Explicit values keep the emulator's defaults from producing a perpetual diff.
  integration_http_method = "POST"
  passthrough_behavior    = "WHEN_NO_MATCH"
  response_transfer_mode  = "BUFFERED"
  cache_key_parameters    = []
  request_parameters      = {}

  request_templates = {
    "application/json" = jsonencode({ statusCode = 200 })
  }
}

resource "aws_api_gateway_method_response" "mock" {
  for_each = local.mock_methods

  rest_api_id = aws_api_gateway_rest_api.this.id
  resource_id = local.resource_ids[each.value.resource]
  http_method = aws_api_gateway_method.this[each.key].http_method
  status_code = "200"

  response_models = {
    "application/json" = "Empty"
  }

  response_parameters = {
    "method.response.header.Access-Control-Allow-Origin"  = true
    "method.response.header.Access-Control-Allow-Methods" = true
    "method.response.header.Access-Control-Allow-Headers" = true
    "method.response.header.Access-Control-Max-Age"       = true
  }
}

resource "aws_api_gateway_integration_response" "mock" {
  for_each = local.mock_methods

  rest_api_id = aws_api_gateway_rest_api.this.id
  resource_id = local.resource_ids[each.value.resource]
  http_method = aws_api_gateway_method.this[each.key].http_method
  status_code = aws_api_gateway_method_response.mock[each.key].status_code

  response_parameters = {
    "method.response.header.Access-Control-Allow-Origin"  = "'${var.cors_allow_origin}'"
    "method.response.header.Access-Control-Allow-Methods" = "'${local.cors_allow_methods[each.value.resource]}'"
    "method.response.header.Access-Control-Allow-Headers" = "'${local.cors_allow_headers}'"
    "method.response.header.Access-Control-Max-Age"       = "'${local.cors_max_age}'"
  }

  depends_on = [aws_api_gateway_integration.mock]
}

# CORS on gateway-generated errors so the browser can read them too.
resource "aws_api_gateway_gateway_response" "default_4xx" {
  rest_api_id   = aws_api_gateway_rest_api.this.id
  response_type = "DEFAULT_4XX"

  response_templates = {
    "application/json" = "{\"message\":$context.error.messageString}"
  }

  response_parameters = {
    "gatewayresponse.header.Access-Control-Allow-Origin"  = "'${var.cors_allow_origin}'"
    "gatewayresponse.header.Access-Control-Allow-Methods" = "'GET,POST,PATCH,DELETE,OPTIONS'"
    "gatewayresponse.header.Access-Control-Allow-Headers" = "'${local.cors_allow_headers}'"
  }
}

resource "aws_api_gateway_gateway_response" "default_5xx" {
  rest_api_id   = aws_api_gateway_rest_api.this.id
  response_type = "DEFAULT_5XX"

  response_templates = {
    "application/json" = "{\"message\":$context.error.messageString}"
  }

  response_parameters = {
    "gatewayresponse.header.Access-Control-Allow-Origin"  = "'${var.cors_allow_origin}'"
    "gatewayresponse.header.Access-Control-Allow-Methods" = "'GET,POST,PATCH,DELETE,OPTIONS'"
    "gatewayresponse.header.Access-Control-Allow-Headers" = "'${local.cors_allow_headers}'"
  }
}

resource "aws_api_gateway_gateway_response" "auth" {
  for_each = local.cors_gateway_responses

  rest_api_id   = aws_api_gateway_rest_api.this.id
  response_type = each.value
  status_code   = local.auth_response_status[each.value]

  response_templates = {
    "application/json" = "{\"message\":$context.error.messageString}"
  }

  response_parameters = {
    "gatewayresponse.header.Access-Control-Allow-Origin"  = "'${var.cors_allow_origin}'"
    "gatewayresponse.header.Access-Control-Allow-Methods" = "'GET,POST,PATCH,DELETE,OPTIONS'"
    "gatewayresponse.header.Access-Control-Allow-Headers" = "'${local.cors_allow_headers}'"
  }
}

resource "aws_api_gateway_deployment" "this" {
  rest_api_id = aws_api_gateway_rest_api.this.id

  # Hash stable configuration values, not provider-normalized resource objects:
  # the emulator can rewrite resource attributes between plan and apply.
  triggers = {
    redeployment = sha1(jsonencode({
      routes              = [for key, value in local.methods : "${key}:${value.auth}"]
      proxy_file_function = aws_lambda_function.file_service.invoke_arn
      proxy_bff_function  = aws_lambda_function.bff.invoke_arn
      authorizer          = aws_api_gateway_authorizer.this.id
      lambda_package_hash = try(filebase64sha256(var.lambda_package_path), "")
      cors_origin         = var.cors_allow_origin
      response_types      = [for response_type in local.cors_gateway_responses : response_type]
    }))
  }

  lifecycle {
    create_before_destroy = true
  }

  depends_on = [
    aws_api_gateway_authorizer.this,
    aws_api_gateway_integration.proxy_file,
    aws_api_gateway_integration.proxy_bff,
    aws_api_gateway_integration.mock,
    aws_api_gateway_integration_response.mock,
    aws_api_gateway_gateway_response.default_4xx,
    aws_api_gateway_gateway_response.default_5xx,
    aws_api_gateway_gateway_response.auth,
  ]
}

resource "aws_cloudwatch_log_group" "access" {
  name              = "/aws/apigateway/${local.api_name}"
  retention_in_days = var.log_retention_days
  kms_key_id        = var.kms_key_arn

  tags = merge(local.tags, {
    Name = "/aws/apigateway/${local.api_name}"
  })
}

resource "aws_api_gateway_account" "this" {
  cloudwatch_role_arn = aws_iam_role.apigw_cloudwatch.arn

  depends_on = [aws_iam_role_policy_attachment.apigw_cloudwatch]
}

resource "aws_api_gateway_stage" "this" {
  rest_api_id   = aws_api_gateway_rest_api.this.id
  deployment_id = aws_api_gateway_deployment.this.id
  stage_name    = local.stage_name

  # X-Ray tracing stays off. xray:PutTraceSegments and xray:PutTelemetryRecords do
  # not support resource-level permissions, so enabling them requires Resource "*",
  # which the SECURITY.md IAM baseline forbids. Lambda tracing is PassThrough for
  # the same reason (see lambda.tf); OpenTelemetry/OTLP is the tracing path
  # (ADR-0017). Recorded tracing gap: no X-Ray persistence in v1.
  xray_tracing_enabled = false

  access_log_settings {
    destination_arn = aws_cloudwatch_log_group.access.arn
    format = jsonencode({
      requestId          = "$context.requestId"
      extendedRequestId  = "$context.extendedRequestId"
      sourceIp           = "$context.identity.sourceIp"
      userAgent          = "$context.identity.userAgent"
      requestTime        = "$context.requestTime"
      httpMethod         = "$context.httpMethod"
      resourcePath       = "$context.resourcePath"
      status             = "$context.status"
      protocol           = "$context.protocol"
      responseLength     = "$context.responseLength"
      integrationLatency = "$context.integrationLatency"
      responseLatency    = "$context.responseLatency"
      authorizerError    = "$context.authorizer.error"
      errorMessage       = "$context.error.message"
      errorResponseType  = "$context.error.responseType"
    })
  }

  tags = merge(local.tags, {
    Name = "${local.api_name}-${local.stage_name}"
  })

  depends_on = [aws_api_gateway_account.this]
}

resource "aws_api_gateway_method_settings" "this" {
  rest_api_id = aws_api_gateway_rest_api.this.id
  stage_name  = aws_api_gateway_stage.this.stage_name
  method_path = "*/*"

  settings {
    metrics_enabled        = true
    logging_level          = "INFO"
    data_trace_enabled     = false
    throttling_rate_limit  = local.throttle_rate_limit
    throttling_burst_limit = local.throttle_burst_limit
  }
}
