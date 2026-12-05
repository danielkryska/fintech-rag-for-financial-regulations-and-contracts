locals {
  raw_docs_bucket_arn   = "arn:${data.aws_partition.current.partition}:s3:::${var.raw_docs_bucket}"
  documents_table_arn   = "arn:${data.aws_partition.current.partition}:dynamodb:${data.aws_region.current.region}:${data.aws_caller_identity.current.account_id}:table/${var.documents_table}"
  default_event_bus_arn = "arn:${data.aws_partition.current.partition}:events:${data.aws_region.current.region}:${data.aws_caller_identity.current.account_id}:event-bus/default"
  pii_map_table_arn     = aws_dynamodb_table.pii_map.arn
  pii_map_index_arn     = "${aws_dynamodb_table.pii_map.arn}/index/GSI1"
  ner_endpoint_arn      = "arn:${data.aws_partition.current.partition}:sagemaker:${data.aws_region.current.region}:${data.aws_caller_identity.current.account_id}:endpoint/${var.name_prefix}-ner-endpoint-${var.env}"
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

data "aws_iam_policy_document" "sagemaker_assume_role" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["sagemaker.amazonaws.com"]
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

resource "aws_iam_role" "orchestrator" {
  name                 = "${var.name_prefix}-orchestrator-${var.env}"
  description          = "Processing orchestrator Lambda execution role (${var.env})"
  assume_role_policy   = data.aws_iam_policy_document.lambda_assume_role.json
  permissions_boundary = var.permission_boundary_arn

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-orchestrator-${var.env}"
  })
}

resource "aws_iam_role" "pdf" {
  name                 = "${var.name_prefix}-pdf-worker-${var.env}"
  description          = "PDF extraction worker Lambda execution role (${var.env})"
  assume_role_policy   = data.aws_iam_policy_document.lambda_assume_role.json
  permissions_boundary = var.permission_boundary_arn

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-pdf-worker-${var.env}"
  })
}

resource "aws_iam_role" "pii" {
  name                 = "${var.name_prefix}-pii-worker-${var.env}"
  description          = "PII redaction worker Lambda execution role (${var.env})"
  assume_role_policy   = data.aws_iam_policy_document.lambda_assume_role.json
  permissions_boundary = var.permission_boundary_arn

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-pii-worker-${var.env}"
  })
}

resource "aws_iam_role" "temp_reg" {
  name                 = "${var.name_prefix}-temp-reg-worker-${var.env}"
  description          = "Promotion worker Lambda execution role (${var.env})"
  assume_role_policy   = data.aws_iam_policy_document.lambda_assume_role.json
  permissions_boundary = var.permission_boundary_arn

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-temp-reg-worker-${var.env}"
  })
}

resource "aws_iam_role" "pii_task" {
  count = var.emulator ? 0 : 1

  name                 = "${var.name_prefix}-pii-worker-task-${var.env}"
  description          = "PII redaction Fargate task role (${var.env})"
  assume_role_policy   = data.aws_iam_policy_document.ecs_tasks_assume_role.json
  permissions_boundary = var.permission_boundary_arn

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-pii-worker-task-${var.env}"
  })
}

resource "aws_iam_role" "pii_execution" {
  count = var.emulator ? 0 : 1

  name                 = "${var.name_prefix}-pii-worker-execution-${var.env}"
  description          = "PII redaction Fargate execution role (${var.env})"
  assume_role_policy   = data.aws_iam_policy_document.ecs_tasks_assume_role.json
  permissions_boundary = var.permission_boundary_arn

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-pii-worker-execution-${var.env}"
  })
}

resource "aws_iam_role" "sagemaker_ner" {
  count = var.emulator ? 0 : 1

  name                 = "${var.name_prefix}-ner-${var.env}"
  description          = "SageMaker NER endpoint execution role (${var.env})"
  assume_role_policy   = data.aws_iam_policy_document.sagemaker_assume_role.json
  permissions_boundary = var.permission_boundary_arn

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-ner-${var.env}"
  })
}

data "aws_iam_policy_document" "orchestrator" {
  statement {
    sid       = "WriteOwnLogs"
    effect    = "Allow"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.orchestrator.arn}:*"]
  }

  statement {
    sid    = "ConsumeOrchestratorQueue"
    effect = "Allow"
    actions = [
      "sqs:ChangeMessageVisibility",
      "sqs:DeleteMessage",
      "sqs:GetQueueAttributes",
      "sqs:ReceiveMessage",
    ]
    resources = [aws_sqs_queue.workflow["orchestrator"].arn]
  }

  statement {
    sid       = "SendWorkflowJobs"
    effect    = "Allow"
    actions   = ["sqs:SendMessage"]
    resources = [for key in ["pdf", "pii", "temp_reg"] : aws_sqs_queue.workflow[key].arn]
  }

  statement {
    sid    = "DocumentsTable"
    effect = "Allow"
    actions = [
      "dynamodb:GetItem",
      "dynamodb:PutItem",
      "dynamodb:Query",
      "dynamodb:UpdateItem",
    ]
    resources = [
      local.documents_table_arn,
      "${local.documents_table_arn}/index/GSI1",
    ]
  }

  statement {
    sid    = "ProcessingTable"
    effect = "Allow"
    actions = [
      "dynamodb:GetItem",
      "dynamodb:PutItem",
      "dynamodb:UpdateItem",
    ]
    resources = [aws_dynamodb_table.temp_meta.arn]
  }

  statement {
    sid       = "ReadRawObjects"
    effect    = "Allow"
    actions   = ["s3:GetObject"]
    resources = ["${local.raw_docs_bucket_arn}/raw/*"]
  }

  statement {
    sid       = "WriteQuarantineObjects"
    effect    = "Allow"
    actions   = ["s3:PutObject"]
    resources = ["${aws_s3_bucket.quarantine.arn}/quarantine/*"]
  }

  statement {
    sid       = "WormAuditAppend"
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

  source_policy_documents = [data.aws_iam_policy_document.eni.json]
}

data "aws_iam_policy_document" "pdf" {
  statement {
    sid       = "WriteOwnLogs"
    effect    = "Allow"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.pdf.arn}:*"]
  }

  statement {
    sid    = "ConsumePdfQueue"
    effect = "Allow"
    actions = [
      "sqs:ChangeMessageVisibility",
      "sqs:DeleteMessage",
      "sqs:GetQueueAttributes",
      "sqs:ReceiveMessage",
    ]
    resources = [aws_sqs_queue.workflow["pdf"].arn]
  }

  statement {
    sid       = "ReportStepDone"
    effect    = "Allow"
    actions   = ["sqs:SendMessage"]
    resources = [aws_sqs_queue.workflow["orchestrator"].arn]
  }

  statement {
    sid       = "ReadRawObjects"
    effect    = "Allow"
    actions   = ["s3:GetObject"]
    resources = ["${local.raw_docs_bucket_arn}/raw/*"]
  }

  statement {
    sid    = "ExtractObjects"
    effect = "Allow"
    actions = [
      "s3:GetObject",
      "s3:PutObject",
    ]
    resources = ["${aws_s3_bucket.temp_chunks.arn}/extract/*"]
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

  source_policy_documents = [data.aws_iam_policy_document.eni.json]
}

data "aws_iam_policy_document" "pii" {
  statement {
    sid       = "WriteOwnLogs"
    effect    = "Allow"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.pii.arn}:*"]
  }

  statement {
    sid    = "ConsumePiiQueue"
    effect = "Allow"
    actions = [
      "sqs:ChangeMessageVisibility",
      "sqs:DeleteMessage",
      "sqs:GetQueueAttributes",
      "sqs:ReceiveMessage",
    ]
    resources = [aws_sqs_queue.workflow["pii"].arn]
  }

  statement {
    sid       = "ReportStepDone"
    effect    = "Allow"
    actions   = ["sqs:SendMessage"]
    resources = [aws_sqs_queue.workflow["orchestrator"].arn]
  }

  statement {
    sid    = "ReadExtractObjects"
    effect = "Allow"
    actions = [
      "s3:GetObject",
    ]
    resources = ["${aws_s3_bucket.temp_chunks.arn}/extract/*"]
  }

  statement {
    sid    = "WritePiiObjects"
    effect = "Allow"
    actions = [
      "s3:GetObject",
      "s3:PutObject",
    ]
    resources = ["${aws_s3_bucket.temp_chunks.arn}/pii/*"]
  }

  statement {
    sid       = "WormAuditAppend"
    effect    = "Allow"
    actions   = ["s3:PutObject"]
    resources = ["${var.audit_bucket_arn}/audit/*"]
  }

  statement {
    sid    = "PiiMapTable"
    effect = "Allow"
    actions = [
      "dynamodb:GetItem",
      "dynamodb:PutItem",
      "dynamodb:Query",
      "dynamodb:UpdateItem",
    ]
    resources = [local.pii_map_table_arn, local.pii_map_index_arn]
  }

  statement {
    sid    = "PiiKey"
    effect = "Allow"
    actions = [
      "kms:Decrypt",
      "kms:GenerateDataKey",
    ]
    resources = [var.pii_kms_key_arn]
  }

  statement {
    sid    = "PiiKeyDynamoDb"
    effect = "Allow"
    actions = [
      "kms:CreateGrant",
      "kms:Decrypt",
      "kms:DescribeKey",
      "kms:Encrypt",
      "kms:GenerateDataKey*",
      "kms:ReEncrypt*",
    ]
    resources = [var.pii_kms_key_arn]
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

  source_policy_documents = [data.aws_iam_policy_document.eni.json]
}

data "aws_iam_policy_document" "temp_reg" {
  statement {
    sid       = "WriteOwnLogs"
    effect    = "Allow"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.temp_reg.arn}:*"]
  }

  statement {
    sid    = "ConsumeTempRegQueue"
    effect = "Allow"
    actions = [
      "sqs:ChangeMessageVisibility",
      "sqs:DeleteMessage",
      "sqs:GetQueueAttributes",
      "sqs:ReceiveMessage",
    ]
    resources = [aws_sqs_queue.workflow["temp_reg"].arn]
  }

  statement {
    sid       = "ReportStepDone"
    effect    = "Allow"
    actions   = ["sqs:SendMessage"]
    resources = [aws_sqs_queue.workflow["orchestrator"].arn]
  }

  statement {
    sid       = "ReadPiiObjects"
    effect    = "Allow"
    actions   = ["s3:GetObject"]
    resources = ["${aws_s3_bucket.temp_chunks.arn}/pii/*"]
  }

  statement {
    sid       = "WriteProcessedObjects"
    effect    = "Allow"
    actions   = ["s3:PutObject"]
    resources = ["${aws_s3_bucket.processed.arn}/processed/*"]
  }

  statement {
    sid    = "DocumentsTable"
    effect = "Allow"
    actions = [
      "dynamodb:GetItem",
      "dynamodb:UpdateItem",
    ]
    resources = [local.documents_table_arn]
  }

  statement {
    sid    = "WormAuditMarker"
    effect = "Allow"
    actions = [
      "s3:GetObject",
      "s3:PutObject",
    ]
    resources = ["${var.audit_bucket_arn}/audit/*"]
  }

  statement {
    sid       = "PublishProcessed"
    effect    = "Allow"
    actions   = ["events:PutEvents"]
    resources = [local.default_event_bus_arn]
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

  source_policy_documents = [data.aws_iam_policy_document.eni.json]
}

data "aws_iam_policy_document" "pii_task" {
  count = var.emulator ? 0 : 1

  statement {
    sid    = "ConsumePiiQueue"
    effect = "Allow"
    actions = [
      "sqs:ChangeMessageVisibility",
      "sqs:DeleteMessage",
      "sqs:GetQueueAttributes",
      "sqs:ReceiveMessage",
    ]
    resources = [aws_sqs_queue.workflow["pii"].arn]
  }

  statement {
    sid       = "ReportStepDone"
    effect    = "Allow"
    actions   = ["sqs:SendMessage"]
    resources = [aws_sqs_queue.workflow["orchestrator"].arn]
  }

  statement {
    sid       = "ReadExtractObjects"
    effect    = "Allow"
    actions   = ["s3:GetObject"]
    resources = ["${aws_s3_bucket.temp_chunks.arn}/extract/*"]
  }

  statement {
    sid    = "WritePiiObjects"
    effect = "Allow"
    actions = [
      "s3:GetObject",
      "s3:PutObject",
    ]
    resources = ["${aws_s3_bucket.temp_chunks.arn}/pii/*"]
  }

  statement {
    sid       = "WormAuditAppend"
    effect    = "Allow"
    actions   = ["s3:PutObject"]
    resources = ["${var.audit_bucket_arn}/audit/*"]
  }

  statement {
    sid    = "PiiMapTable"
    effect = "Allow"
    actions = [
      "dynamodb:GetItem",
      "dynamodb:PutItem",
      "dynamodb:Query",
      "dynamodb:UpdateItem",
    ]
    resources = [local.pii_map_table_arn, local.pii_map_index_arn]
  }

  statement {
    sid    = "PiiKey"
    effect = "Allow"
    actions = [
      "kms:Decrypt",
      "kms:GenerateDataKey",
    ]
    resources = [var.pii_kms_key_arn]
  }

  statement {
    sid    = "PiiKeyDynamoDb"
    effect = "Allow"
    actions = [
      "kms:CreateGrant",
      "kms:Decrypt",
      "kms:DescribeKey",
      "kms:Encrypt",
      "kms:GenerateDataKey*",
      "kms:ReEncrypt*",
    ]
    resources = [var.pii_kms_key_arn]
  }

  # Reserved for the deferred production NER adapter: the client currently
  # posts to NER_URL/detect, while SageMaker serves /invocations.
  statement {
    sid       = "InvokeNerEndpoint"
    effect    = "Allow"
    actions   = ["sagemaker:InvokeEndpoint"]
    resources = [local.ner_endpoint_arn]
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

data "aws_iam_policy_document" "pii_execution" {
  count = var.emulator ? 0 : 1

  # The ECR token API is account-level; Resource "*" is the API's only form.
  statement {
    sid       = "EcrAuthorization"
    effect    = "Allow"
    actions   = ["ecr:GetAuthorizationToken"]
    resources = ["*"]
  }

  statement {
    sid    = "PullPiiWorkerImage"
    effect = "Allow"
    actions = [
      "ecr:BatchCheckLayerAvailability",
      "ecr:BatchGetImage",
      "ecr:GetDownloadUrlForLayer",
    ]
    resources = [aws_ecr_repository.pii_worker.arn]
  }

  statement {
    sid       = "WriteOwnLogs"
    effect    = "Allow"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.pii_ecs.arn}:*"]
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

data "aws_iam_policy_document" "sagemaker_ner" {
  count = var.emulator ? 0 : 1

  # The ECR token API is account-level; Resource "*" is the API's only form.
  statement {
    sid       = "EcrAuthorization"
    effect    = "Allow"
    actions   = ["ecr:GetAuthorizationToken"]
    resources = ["*"]
  }

  statement {
    sid    = "PullNerImage"
    effect = "Allow"
    actions = [
      "ecr:BatchCheckLayerAvailability",
      "ecr:BatchGetImage",
      "ecr:GetDownloadUrlForLayer",
    ]
    resources = [aws_ecr_repository.ner.arn]
  }

  statement {
    sid       = "WriteOwnLogs"
    effect    = "Allow"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.sagemaker_ner[0].arn}:*"]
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

resource "aws_iam_policy" "orchestrator" {
  name        = "${var.name_prefix}-orchestrator-${var.env}"
  description = "Least-privilege orchestrator access (${var.env})"
  policy      = data.aws_iam_policy_document.orchestrator.json

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-orchestrator-${var.env}"
  })
}

resource "aws_iam_policy" "pdf" {
  name        = "${var.name_prefix}-pdf-worker-${var.env}"
  description = "Least-privilege PDF worker access (${var.env})"
  policy      = data.aws_iam_policy_document.pdf.json

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-pdf-worker-${var.env}"
  })
}

resource "aws_iam_policy" "pii" {
  name        = "${var.name_prefix}-pii-worker-${var.env}"
  description = "Least-privilege PII worker access (${var.env})"
  policy      = data.aws_iam_policy_document.pii.json

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-pii-worker-${var.env}"
  })
}

resource "aws_iam_policy" "temp_reg" {
  name        = "${var.name_prefix}-temp-reg-worker-${var.env}"
  description = "Least-privilege promotion worker access (${var.env})"
  policy      = data.aws_iam_policy_document.temp_reg.json

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-temp-reg-worker-${var.env}"
  })
}

resource "aws_iam_policy" "pii_task" {
  count = var.emulator ? 0 : 1

  name        = "${var.name_prefix}-pii-worker-task-${var.env}"
  description = "Least-privilege PII redaction task access (${var.env})"
  policy      = data.aws_iam_policy_document.pii_task[0].json

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-pii-worker-task-${var.env}"
  })
}

resource "aws_iam_policy" "pii_execution" {
  count = var.emulator ? 0 : 1

  name        = "${var.name_prefix}-pii-worker-execution-${var.env}"
  description = "PII redaction task execution access (${var.env})"
  policy      = data.aws_iam_policy_document.pii_execution[0].json

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-pii-worker-execution-${var.env}"
  })
}

resource "aws_iam_policy" "sagemaker_ner" {
  count = var.emulator ? 0 : 1

  name        = "${var.name_prefix}-ner-${var.env}"
  description = "SageMaker NER endpoint access (${var.env})"
  policy      = data.aws_iam_policy_document.sagemaker_ner[0].json

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-ner-${var.env}"
  })
}

resource "aws_iam_role_policy_attachment" "orchestrator" {
  role       = aws_iam_role.orchestrator.name
  policy_arn = aws_iam_policy.orchestrator.arn
}

resource "aws_iam_role_policy_attachment" "pdf" {
  role       = aws_iam_role.pdf.name
  policy_arn = aws_iam_policy.pdf.arn
}

resource "aws_iam_role_policy_attachment" "pii" {
  role       = aws_iam_role.pii.name
  policy_arn = aws_iam_policy.pii.arn
}

resource "aws_iam_role_policy_attachment" "temp_reg" {
  role       = aws_iam_role.temp_reg.name
  policy_arn = aws_iam_policy.temp_reg.arn
}

resource "aws_iam_role_policy_attachment" "pii_task" {
  count = var.emulator ? 0 : 1

  role       = aws_iam_role.pii_task[0].name
  policy_arn = aws_iam_policy.pii_task[0].arn
}

resource "aws_iam_role_policy_attachment" "pii_execution" {
  count = var.emulator ? 0 : 1

  role       = aws_iam_role.pii_execution[0].name
  policy_arn = aws_iam_policy.pii_execution[0].arn
}

resource "aws_iam_role_policy_attachment" "sagemaker_ner" {
  count = var.emulator ? 0 : 1

  role       = aws_iam_role.sagemaker_ner[0].name
  policy_arn = aws_iam_policy.sagemaker_ner[0].arn
}
