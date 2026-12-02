locals {
  tags = merge(var.tags, {
    Environment = var.env
  })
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
