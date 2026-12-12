data "aws_caller_identity" "current" {}

locals {
  gateway_services = var.enable_gateway_endpoints ? toset(["s3", "dynamodb"]) : toset([])
  interface_services = (
    var.enable_interface_endpoints ? toset(var.interface_endpoint_services) : toset([])
  )
}

# Least-privilege endpoint policies. Each interface endpoint allows only the API
# actions the workload makes through it, scoped to this account's ARNs where the
# service supports resource-level permissions. Actions that AWS documents as not
# supporting resource-level permissions keep a "*" resource, with the reason
# inline; they never use a "*" action.
locals {
  interface_endpoint_policies = {
    sqs = [
      {
        actions = [
          "sqs:ChangeMessageVisibility",
          "sqs:DeleteMessage",
          "sqs:GetQueueAttributes",
          "sqs:GetQueueUrl",
          "sqs:ReceiveMessage",
          "sqs:SendMessage",
        ]
        resources = [
          "arn:aws:sqs:${var.region}:${data.aws_caller_identity.current.account_id}:rag-*",
        ]
      },
    ]

    kms = [
      {
        actions = [
          "kms:Decrypt",
          "kms:DescribeKey",
          "kms:Encrypt",
          "kms:GenerateDataKey",
          "kms:GenerateDataKeyWithoutPlaintext",
        ]
        resources = [
          "arn:aws:kms:${var.region}:${data.aws_caller_identity.current.account_id}:key/*",
        ]
      },
    ]

    secretsmanager = [
      {
        actions = [
          "secretsmanager:DescribeSecret",
          "secretsmanager:GetSecretValue",
        ]
        resources = [
          "arn:aws:secretsmanager:${var.region}:${data.aws_caller_identity.current.account_id}:secret:rag/*",
        ]
      },
    ]

    sts = [
      {
        actions = ["sts:AssumeRole"]
        resources = [
          "arn:aws:iam::${data.aws_caller_identity.current.account_id}:role/rag-*",
        ]
      },
      {
        # sts:GetCallerIdentity does not support resource-level permissions.
        actions   = ["sts:GetCallerIdentity"]
        resources = ["*"]
      },
    ]

    logs = [
      {
        actions = [
          "logs:CreateLogGroup",
          "logs:CreateLogStream",
          "logs:DescribeLogStreams",
          "logs:PutLogEvents",
        ]
        resources = [
          "arn:aws:logs:${var.region}:${data.aws_caller_identity.current.account_id}:log-group:*",
          "arn:aws:logs:${var.region}:${data.aws_caller_identity.current.account_id}:log-group:*:*",
        ]
      },
    ]

    monitoring = [
      {
        # cloudwatch:PutMetricData does not support resource-level permissions.
        actions   = ["cloudwatch:PutMetricData"]
        resources = ["*"]
      },
    ]

    events = [
      {
        actions = ["events:PutEvents"]
        resources = [
          "arn:aws:events:${var.region}:${data.aws_caller_identity.current.account_id}:event-bus/*",
        ]
      },
    ]

    lambda = [
      {
        actions = ["lambda:InvokeFunction"]
        resources = [
          "arn:aws:lambda:${var.region}:${data.aws_caller_identity.current.account_id}:function:rag-*",
        ]
      },
    ]

    execute-api = [
      {
        actions = ["execute-api:Invoke"]
        resources = [
          "arn:aws:execute-api:${var.region}:${data.aws_caller_identity.current.account_id}:*",
        ]
      },
    ]

    "ecr.api" = [
      {
        # ecr:GetAuthorizationToken does not support resource-level permissions.
        actions   = ["ecr:GetAuthorizationToken"]
        resources = ["*"]
      },
      {
        actions = [
          "ecr:BatchCheckLayerAvailability",
          "ecr:BatchGetImage",
          "ecr:CompleteLayerUpload",
          "ecr:DescribeImages",
          "ecr:DescribeRepositories",
          "ecr:GetDownloadUrlForLayer",
          "ecr:InitiateLayerUpload",
          "ecr:PutImage",
          "ecr:UploadLayerPart",
        ]
        resources = [
          "arn:aws:ecr:${var.region}:${data.aws_caller_identity.current.account_id}:repository/*",
        ]
      },
    ]

    "ecr.dkr" = [
      {
        actions = [
          "ecr:BatchCheckLayerAvailability",
          "ecr:BatchGetImage",
          "ecr:GetDownloadUrlForLayer",
        ]
        resources = [
          "arn:aws:ecr:${var.region}:${data.aws_caller_identity.current.account_id}:repository/*",
        ]
      },
    ]

    ecs = [
      {
        # ECS container-instance, polling, and task-state actions used by the
        # ECS agent do not support resource-level permissions.
        actions = [
          "ecs:DeregisterContainerInstance",
          "ecs:DiscoverPollEndpoint",
          "ecs:Poll",
          "ecs:RegisterContainerInstance",
          "ecs:RegisterTaskDefinition",
          "ecs:StartTelemetrySession",
          "ecs:SubmitContainerStateChange",
          "ecs:SubmitTaskStateChange",
        ]
        resources = ["*"]
      },
    ]

    "ecs-agent" = [
      {
        # ECS agent actions do not support resource-level permissions.
        actions = [
          "ecs:DeregisterContainerInstance",
          "ecs:DiscoverPollEndpoint",
          "ecs:Poll",
          "ecs:RegisterContainerInstance",
          "ecs:StartTelemetrySession",
          "ecs:SubmitContainerStateChange",
          "ecs:SubmitTaskStateChange",
        ]
        resources = ["*"]
      },
    ]

    "ecs-telemetry" = [
      {
        # ecs:StartTelemetrySession does not support resource-level permissions.
        actions   = ["ecs:StartTelemetrySession"]
        resources = ["*"]
      },
    ]

    "bedrock-runtime" = [
      {
        actions = [
          "bedrock:InvokeModel",
          "bedrock:InvokeModelWithResponseStream",
        ]
        resources = [
          "arn:aws:bedrock:${var.region}::foundation-model/*",
          "arn:aws:bedrock:${var.region}:${data.aws_caller_identity.current.account_id}:inference-profile/*",
        ]
      },
    ]

    "bedrock-agent-runtime" = [
      {
        actions = [
          "bedrock:InvokeAgent",
          "bedrock:Rerank",
          "bedrock:Retrieve",
          "bedrock:RetrieveAndGenerate",
        ]
        resources = [
          "arn:aws:bedrock:${var.region}::foundation-model/*",
          "arn:aws:bedrock:${var.region}:${data.aws_caller_identity.current.account_id}:inference-profile/*",
        ]
      },
    ]

    "sagemaker.runtime" = [
      {
        actions = ["sagemaker:InvokeEndpoint"]
        resources = [
          "arn:aws:sagemaker:${var.region}:${data.aws_caller_identity.current.account_id}:endpoint/*",
        ]
      },
    ]
  }
}

data "aws_iam_policy_document" "gateway" {
  for_each = local.gateway_services

  statement {
    sid    = "AllowRagResourcesOnly"
    effect = "Allow"

    principals {
      type        = "*"
      identifiers = ["*"]
    }

    actions = (
      each.key == "s3"
      ? ["s3:*"]
      : ["dynamodb:*"]
    )

    resources = (
      each.key == "s3"
      ? [
        "arn:aws:s3:::rag-*",
        "arn:aws:s3:::rag-*/*",
      ]
      : [
        "arn:aws:dynamodb:*:*:table/rag-*",
        "arn:aws:dynamodb:*:*:table/rag-*/index/*",
      ]
    )

    condition {
      test     = "StringEquals"
      variable = "aws:PrincipalAccount"
      values   = [data.aws_caller_identity.current.account_id]
    }
  }
}

resource "aws_vpc_endpoint" "gateway" {
  for_each = local.gateway_services

  vpc_id            = aws_vpc.main.id
  service_name      = "com.amazonaws.${var.region}.${each.key}"
  vpc_endpoint_type = "Gateway"

  # The LLM egress route tables also carry the gateway-endpoint routes, so the
  # answer and retrieve workers reach S3 and DynamoDB without the internet.
  route_table_ids = concat(aws_route_table.main[*].id, aws_route_table.llm_egress_private[*].id)
  policy          = data.aws_iam_policy_document.gateway[each.key].json

  tags = merge(var.tags, {
    Name        = "rag-${each.key}-endpoint-${var.env}"
    Environment = var.env
  })
}

data "aws_iam_policy_document" "interface" {
  for_each = local.interface_services

  dynamic "statement" {
    for_each = local.interface_endpoint_policies[each.key]

    content {
      sid    = statement.key == 0 ? "AllowAccountOnly" : "AllowAccountOnly${statement.key}"
      effect = "Allow"

      principals {
        type        = "*"
        identifiers = ["*"]
      }

      actions   = statement.value.actions
      resources = statement.value.resources

      condition {
        test     = "StringEquals"
        variable = "aws:PrincipalAccount"
        values   = [data.aws_caller_identity.current.account_id]
      }
    }
  }
}

resource "aws_vpc_endpoint" "interface" {
  for_each = local.interface_services

  vpc_id              = aws_vpc.main.id
  service_name        = "com.amazonaws.${var.region}.${each.key}"
  vpc_endpoint_type   = "Interface"
  subnet_ids          = aws_subnet.endpoints[*].id
  security_group_ids  = [aws_security_group.endpoints.id]
  private_dns_enabled = true
  policy              = data.aws_iam_policy_document.interface[each.key].json

  tags = merge(var.tags, {
    Name        = "rag-${each.key}-endpoint-${var.env}"
    Environment = var.env
  })
}
