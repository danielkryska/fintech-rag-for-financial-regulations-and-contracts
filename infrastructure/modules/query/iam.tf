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
