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

data "aws_iam_policy_document" "ecs_tasks_assume_role" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["ecs-tasks.amazonaws.com"]
    }
  }
}

# AWS requires these ENI actions for a VPC Lambda; they are the documented
# exception to the no-wildcard-resource rule.
data "aws_iam_policy_document" "eni" {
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

resource "aws_iam_role" "answer" {
  name                 = "${var.name_prefix}-answer-${var.env}"
  description          = "Answer worker Lambda execution role (${var.env})"
  assume_role_policy   = data.aws_iam_policy_document.lambda_assume_role.json
  permissions_boundary = var.permission_boundary_arn

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-answer-${var.env}"
  })
}

data "aws_iam_policy_document" "answer" {
  statement {
    sid       = "WriteOwnLogs"
    effect    = "Allow"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.answer.arn}:*"]
  }

  statement {
    sid    = "ConsumeAnswerQueue"
    effect = "Allow"
    actions = [
      "sqs:ChangeMessageVisibility",
      "sqs:DeleteMessage",
      "sqs:GetQueueAttributes",
      "sqs:ReceiveMessage",
    ]
    resources = [aws_sqs_queue.pipeline["answer"].arn]
  }

  # The usage marker, the per-user and per-tenant counters arrive in one
  # TransactWriteItems; the reserved balance is never touched.
  statement {
    sid       = "CommitUsage"
    effect    = "Allow"
    actions   = ["dynamodb:PutItem", "dynamodb:UpdateItem"]
    resources = [var.quota_table_arn]
  }

  statement {
    sid       = "WormAuditAppend"
    effect    = "Allow"
    actions   = ["s3:PutObject"]
    resources = ["${var.audit_bucket_arn}/audit/*"]
  }

  statement {
    sid       = "ReadClassifierModels"
    effect    = "Allow"
    actions   = ["s3:GetObject"]
    resources = ["${var.classifier_model_bucket_arn}/*"]
  }

  statement {
    sid    = "SharedKey"
    effect = "Allow"
    actions = [
      "kms:Decrypt",
      "kms:DescribeKey",
      "kms:GenerateDataKey*",
    ]
    resources = [var.kms_key_arn]
  }

  statement {
    sid       = "ReadClientSecrets"
    effect    = "Allow"
    actions   = ["secretsmanager:GetSecretValue"]
    resources = compact([try(var.secret_arns["oidc/rag-answer"], ""), try(var.secret_arns["llm/api-key"], "")])
  }

  source_policy_documents = [data.aws_iam_policy_document.eni.json]
}

resource "aws_iam_policy" "answer" {
  name        = "${var.name_prefix}-answer-${var.env}"
  description = "Least-privilege answer worker access (${var.env})"
  policy      = data.aws_iam_policy_document.answer.json

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-answer-${var.env}"
  })
}

resource "aws_iam_role_policy_attachment" "answer" {
  role       = aws_iam_role.answer.name
  policy_arn = aws_iam_policy.answer.arn
}

resource "aws_iam_role" "edge_task" {
  count = var.emulator ? 0 : 1

  name                 = "${var.name_prefix}-edge-task-${var.env}"
  description          = "Edge streaming ECS task role (${var.env})"
  assume_role_policy   = data.aws_iam_policy_document.ecs_tasks_assume_role.json
  permissions_boundary = var.permission_boundary_arn

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-edge-task-${var.env}"
  })
}

data "aws_iam_policy_document" "edge_task" {
  statement {
    sid       = "ReadQuestionRecord"
    effect    = "Allow"
    actions   = ["dynamodb:GetItem"]
    resources = [var.questions_table_arn]
  }

  # The second quota check is read-only; the answer worker owns usage.
  statement {
    sid       = "ReadQuotaBucket"
    effect    = "Allow"
    actions   = ["dynamodb:GetItem"]
    resources = [var.quota_table_arn]
  }

  statement {
    sid       = "WormStreamAudit"
    effect    = "Allow"
    actions   = ["s3:PutObject"]
    resources = ["${var.audit_bucket_arn}/audit/*"]
  }

  statement {
    sid    = "SharedKey"
    effect = "Allow"
    actions = [
      "kms:Decrypt",
      "kms:DescribeKey",
      "kms:GenerateDataKey*",
    ]
    resources = [var.kms_key_arn]
  }
}

resource "aws_iam_policy" "edge_task" {
  count = var.emulator ? 0 : 1

  name        = "${var.name_prefix}-edge-task-${var.env}"
  description = "Least-privilege edge streaming task access (${var.env})"
  policy      = data.aws_iam_policy_document.edge_task.json

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-edge-task-${var.env}"
  })
}

resource "aws_iam_role_policy_attachment" "edge_task" {
  count = var.emulator ? 0 : 1

  role       = aws_iam_role.edge_task[0].name
  policy_arn = aws_iam_policy.edge_task[0].arn
}

resource "aws_iam_role" "edge_execution" {
  count = var.emulator ? 0 : 1

  name                 = "${var.name_prefix}-edge-execution-${var.env}"
  description          = "Edge streaming ECS task execution role (${var.env})"
  assume_role_policy   = data.aws_iam_policy_document.ecs_tasks_assume_role.json
  permissions_boundary = var.permission_boundary_arn

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-edge-execution-${var.env}"
  })
}

data "aws_iam_policy_document" "edge_execution" {
  # The ECR token API is account-level; Resource "*" is the API's only form.
  statement {
    sid       = "EcrAuthorization"
    effect    = "Allow"
    actions   = ["ecr:GetAuthorizationToken"]
    resources = ["*"]
  }

  statement {
    sid    = "PullEdgeImage"
    effect = "Allow"
    actions = [
      "ecr:BatchCheckLayerAvailability",
      "ecr:BatchGetImage",
      "ecr:GetDownloadUrlForLayer",
    ]
    resources = [aws_ecr_repository.edge.arn]
  }

  statement {
    sid       = "WriteOwnLogs"
    effect    = "Allow"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.edge.arn}:*"]
  }

  statement {
    sid    = "SharedKey"
    effect = "Allow"
    actions = [
      "kms:Decrypt",
      "kms:GenerateDataKey*",
    ]
    resources = [var.kms_key_arn]
  }
}

resource "aws_iam_policy" "edge_execution" {
  count = var.emulator ? 0 : 1

  name        = "${var.name_prefix}-edge-execution-${var.env}"
  description = "Edge streaming task execution access (${var.env})"
  policy      = data.aws_iam_policy_document.edge_execution.json

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-edge-execution-${var.env}"
  })
}

resource "aws_iam_role_policy_attachment" "edge_execution" {
  count = var.emulator ? 0 : 1

  role       = aws_iam_role.edge_execution[0].name
  policy_arn = aws_iam_policy.edge_execution[0].arn
}
