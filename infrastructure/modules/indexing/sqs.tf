resource "aws_sqs_queue" "indexing_dlq" {
  name                      = "${var.name_prefix}-indexing-${var.env}-dlq"
  message_retention_seconds = 1209600
  kms_master_key_id         = var.kms_key_arn

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-indexing-${var.env}-dlq"
  })
}

resource "aws_sqs_queue" "indexing" {
  name                       = "${var.name_prefix}-indexing-${var.env}"
  message_retention_seconds  = 345600
  visibility_timeout_seconds = 360
  kms_master_key_id          = var.kms_key_arn

  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.indexing_dlq.arn
    maxReceiveCount     = 3
  })

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-indexing-${var.env}"
  })
}

resource "aws_sqs_queue_redrive_allow_policy" "indexing_dlq" {
  queue_url = aws_sqs_queue.indexing_dlq.id

  redrive_allow_policy = jsonencode({
    redrivePermission = "byQueue"
    sourceQueueArns   = [aws_sqs_queue.indexing.arn]
  })
}

data "aws_iam_policy_document" "indexing_queue" {
  statement {
    sid    = "AllowFileProcessedRule"
    effect = "Allow"

    principals {
      type        = "Service"
      identifiers = ["events.amazonaws.com"]
    }

    actions   = ["sqs:SendMessage"]
    resources = [aws_sqs_queue.indexing.arn]

    condition {
      test     = "ArnEquals"
      variable = "aws:SourceArn"
      values   = [aws_cloudwatch_event_rule.manifest_processed.arn]
    }
  }
}

resource "aws_sqs_queue_policy" "indexing" {
  queue_url = aws_sqs_queue.indexing.id
  policy    = data.aws_iam_policy_document.indexing_queue.json
}

resource "aws_sqs_queue" "embedding_dlq" {
  name                      = "${var.name_prefix}-embedding-${var.env}-dlq.fifo"
  fifo_queue                = true
  message_retention_seconds = 1209600
  kms_master_key_id         = var.kms_key_arn

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-embedding-${var.env}-dlq.fifo"
  })
}

resource "aws_sqs_queue" "embedding" {
  name                        = "${var.name_prefix}-embedding-${var.env}.fifo"
  fifo_queue                  = true
  content_based_deduplication = false
  message_retention_seconds   = 345600
  visibility_timeout_seconds  = 360
  kms_master_key_id           = var.kms_key_arn

  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.embedding_dlq.arn
    maxReceiveCount     = 3
  })

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-embedding-${var.env}.fifo"
  })
}

resource "aws_sqs_queue_redrive_allow_policy" "embedding_dlq" {
  queue_url = aws_sqs_queue.embedding_dlq.id

  redrive_allow_policy = jsonencode({
    redrivePermission = "byQueue"
    sourceQueueArns   = [aws_sqs_queue.embedding.arn]
  })
}

resource "aws_sqs_queue" "index_writer_dlq" {
  name                      = "${var.name_prefix}-index-writer-${var.env}-dlq.fifo"
  fifo_queue                = true
  message_retention_seconds = 1209600
  kms_master_key_id         = var.kms_key_arn

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-index-writer-${var.env}-dlq.fifo"
  })
}

resource "aws_sqs_queue" "index_writer" {
  name                        = "${var.name_prefix}-index-writer-${var.env}.fifo"
  fifo_queue                  = true
  content_based_deduplication = false
  message_retention_seconds   = 345600
  visibility_timeout_seconds  = 720
  kms_master_key_id           = var.kms_key_arn

  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.index_writer_dlq.arn
    maxReceiveCount     = 3
  })

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-index-writer-${var.env}.fifo"
  })
}

resource "aws_sqs_queue_redrive_allow_policy" "index_writer_dlq" {
  queue_url = aws_sqs_queue.index_writer_dlq.id

  redrive_allow_policy = jsonencode({
    redrivePermission = "byQueue"
    sourceQueueArns   = [aws_sqs_queue.index_writer.arn]
  })
}
