resource "aws_sqs_queue" "dlq" {
  for_each = var.queues

  name                       = "${trimsuffix(each.value.name, ".fifo")}-dlq.fifo"
  fifo_queue                 = true
  message_retention_seconds  = 1209600
  visibility_timeout_seconds = 60
  kms_master_key_id          = var.kms_key_arn

  tags = merge(local.tags, {
    Name = "${trimsuffix(each.value.name, ".fifo")}-dlq.fifo"
  })
}

resource "aws_sqs_queue" "pipeline" {
  for_each = var.queues

  name                        = each.value.name
  fifo_queue                  = true
  content_based_deduplication = false
  message_retention_seconds   = 345600
  visibility_timeout_seconds  = each.value.visibility
  kms_master_key_id           = var.kms_key_arn

  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.dlq[each.key].arn
    maxReceiveCount     = 3
  })

  tags = merge(local.tags, {
    Name = each.value.name
  })
}

resource "aws_sqs_queue_redrive_allow_policy" "dlq" {
  for_each = var.queues

  queue_url = aws_sqs_queue.dlq[each.key].id

  redrive_allow_policy = jsonencode({
    redrivePermission = "byQueue"
    sourceQueueArns   = [aws_sqs_queue.pipeline[each.key].arn]
  })
}
