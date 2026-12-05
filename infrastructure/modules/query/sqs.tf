locals {
  file_reg_queue_name = "${var.name_prefix}-file-reg-${var.env}"
}

resource "aws_sqs_queue" "file_reg_dlq" {
  name                      = "${local.file_reg_queue_name}-dlq"
  message_retention_seconds = 1209600
  kms_master_key_id         = var.kms_key_arn

  tags = merge(local.tags, {
    Name = "${local.file_reg_queue_name}-dlq"
  })
}

resource "aws_sqs_queue" "file_reg" {
  name                       = local.file_reg_queue_name
  message_retention_seconds  = 345600
  visibility_timeout_seconds = 180
  kms_master_key_id          = var.kms_key_arn

  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.file_reg_dlq.arn
    maxReceiveCount     = 3
  })

  tags = merge(local.tags, {
    Name = local.file_reg_queue_name
  })
}

resource "aws_sqs_queue_redrive_allow_policy" "file_reg_dlq" {
  queue_url = aws_sqs_queue.file_reg_dlq.id

  redrive_allow_policy = jsonencode({
    redrivePermission = "byQueue"
    sourceQueueArns   = [aws_sqs_queue.file_reg.arn]
  })
}

data "aws_iam_policy_document" "file_reg_queue" {
  statement {
    sid    = "AllowEventBridgeRule"
    effect = "Allow"

    principals {
      type        = "Service"
      identifiers = ["events.amazonaws.com"]
    }

    actions   = ["sqs:SendMessage"]
    resources = [aws_sqs_queue.file_reg.arn]

    condition {
      test     = "ArnEquals"
      variable = "aws:SourceArn"
      values   = [var.raw_docs_created_rule_arn]
    }
  }
}

resource "aws_sqs_queue_policy" "file_reg" {
  queue_url = aws_sqs_queue.file_reg.id
  policy    = data.aws_iam_policy_document.file_reg_queue.json
}
