locals {
  file_reg_queue_name = "${var.name_prefix}-file-reg-${var.env}"
}

# The registration queue is standard (fed by an EventBridge rule) with an
# idempotent consumer. Every queue has a DLQ, maxReceiveCount = 3, and SSE-KMS.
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

# S3 Object Created (raw/ prefix) -> EventBridge -> rag-file-reg.
resource "aws_cloudwatch_event_rule" "raw_docs_created" {
  name        = "${var.name_prefix}-raw-docs-created-${var.env}"
  description = "S3 Object Created for raw/ documents (${var.env})"

  event_pattern = jsonencode({
    source      = ["aws.s3"]
    detail-type = ["Object Created"]
    detail = {
      bucket = {
        name = [aws_s3_bucket.raw_docs.id]
      }
      object = {
        key = [{ prefix = "raw/" }]
      }
    }
  })

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-raw-docs-created-${var.env}"
  })
}

resource "aws_cloudwatch_event_target" "raw_docs_created" {
  rule      = aws_cloudwatch_event_rule.raw_docs_created.name
  target_id = "rag-file-reg"
  arn       = aws_sqs_queue.file_reg.arn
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
      values   = [aws_cloudwatch_event_rule.raw_docs_created.arn]
    }
  }
}

resource "aws_sqs_queue_policy" "file_reg" {
  queue_url = aws_sqs_queue.file_reg.id
  policy    = data.aws_iam_policy_document.file_reg_queue.json
}
