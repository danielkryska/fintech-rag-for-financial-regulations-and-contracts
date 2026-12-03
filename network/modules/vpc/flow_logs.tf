resource "aws_kms_key" "flow_logs" {
  count = var.enable_flow_logs ? 1 : 0

  description             = "VPC flow log key (${var.env})"
  deletion_window_in_days = 7
  enable_key_rotation     = true

  tags = merge(var.tags, {
    Name        = "rag-network-${var.env}"
    Environment = var.env
  })
}

resource "aws_kms_alias" "flow_logs" {
  count = var.enable_flow_logs ? 1 : 0

  name          = "alias/rag-network-${var.env}"
  target_key_id = aws_kms_key.flow_logs[0].key_id
}

resource "aws_cloudwatch_log_group" "flow_logs" {
  count = var.enable_flow_logs ? 1 : 0

  name              = "/rag/vpc-flow/${var.env}"
  retention_in_days = var.flow_log_retention_days
  kms_key_id        = aws_kms_key.flow_logs[0].arn

  tags = merge(var.tags, {
    Environment = var.env
  })
}

# Network is applied before modules/shared owns rag-boundary-<env>, so the flow
# log role carries its own equivalent deny boundary.
data "aws_iam_policy_document" "flow_logs_boundary" {
  count = var.enable_flow_logs ? 1 : 0

  statement {
    sid       = "DenyIamAndOrganizations"
    effect    = "Deny"
    actions   = ["iam:*", "organizations:*"]
    resources = ["*"]
  }

  statement {
    sid       = "DenyKeyDeletion"
    effect    = "Deny"
    actions   = ["kms:ScheduleKeyDeletion"]
    resources = ["*"]
  }

  statement {
    sid           = "DenyNonRagS3"
    effect        = "Deny"
    actions       = ["s3:*"]
    not_resources = ["arn:aws:s3:::rag-*", "arn:aws:s3:::rag-*/*"]
  }

  statement {
    sid           = "DenyNonRagDynamoDB"
    effect        = "Deny"
    actions       = ["dynamodb:*"]
    not_resources = ["arn:aws:dynamodb:*:*:table/rag-*", "arn:aws:dynamodb:*:*:table/rag-*/index/*"]
  }
}

resource "aws_iam_policy" "flow_logs_boundary" {
  count = var.enable_flow_logs ? 1 : 0

  name   = "rag-network-boundary-${var.env}"
  policy = data.aws_iam_policy_document.flow_logs_boundary[0].json

  tags = merge(var.tags, {
    Environment = var.env
  })
}

data "aws_iam_policy_document" "flow_logs_assume" {
  count = var.enable_flow_logs ? 1 : 0

  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["vpc-flow-logs.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "flow_logs" {
  count = var.enable_flow_logs ? 1 : 0

  name                 = "rag-vpc-flow-logs-${var.env}"
  assume_role_policy   = data.aws_iam_policy_document.flow_logs_assume[0].json
  permissions_boundary = aws_iam_policy.flow_logs_boundary[0].arn

  tags = merge(var.tags, {
    Environment = var.env
  })
}

data "aws_iam_policy_document" "flow_logs_write" {
  count = var.enable_flow_logs ? 1 : 0

  statement {
    effect = "Allow"

    actions = [
      "logs:CreateLogStream",
      "logs:PutLogEvents",
      "logs:DescribeLogGroups",
      "logs:DescribeLogStreams",
    ]

    resources = ["${aws_cloudwatch_log_group.flow_logs[0].arn}:*"]
  }
}

resource "aws_iam_role_policy" "flow_logs" {
  count = var.enable_flow_logs ? 1 : 0

  name   = "rag-vpc-flow-logs-${var.env}"
  role   = aws_iam_role.flow_logs[0].id
  policy = data.aws_iam_policy_document.flow_logs_write[0].json
}

resource "aws_flow_log" "main" {
  count = var.enable_flow_logs ? 1 : 0

  vpc_id                   = aws_vpc.main.id
  traffic_type             = "ALL"
  log_destination_type     = "cloud-watch-logs"
  log_destination          = aws_cloudwatch_log_group.flow_logs[0].arn
  iam_role_arn             = aws_iam_role.flow_logs[0].arn
  max_aggregation_interval = 60

  tags = merge(var.tags, {
    Name        = "rag-vpc-flow-${var.env}"
    Environment = var.env
  })
}
