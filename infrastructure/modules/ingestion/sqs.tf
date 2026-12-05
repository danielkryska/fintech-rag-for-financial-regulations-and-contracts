locals {
  workflow_queues = {
    orchestrator = {
      name               = "orchestrator"
      visibility_timeout = 180
    }
    pdf = {
      name               = "pdf"
      visibility_timeout = 360
    }
    pii = {
      name               = "pii"
      visibility_timeout = 360
    }
    temp_reg = {
      name               = "temp-reg"
      visibility_timeout = 360
    }
  }

  queue_names = {
    for key, queue in local.workflow_queues :
    key => "${var.name_prefix}-${queue.name}-${var.env}.fifo"
  }
}

resource "aws_sqs_queue" "workflow_dlq" {
  for_each = local.workflow_queues

  name                       = "${var.name_prefix}-${each.value.name}-${var.env}-dlq.fifo"
  fifo_queue                 = true
  message_retention_seconds  = 1209600
  visibility_timeout_seconds = 60
  kms_master_key_id          = var.kms_key_arn

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-${each.value.name}-${var.env}-dlq.fifo"
  })
}

resource "aws_sqs_queue" "workflow" {
  for_each = local.workflow_queues

  name                        = local.queue_names[each.key]
  fifo_queue                  = true
  content_based_deduplication = false
  message_retention_seconds   = 345600
  visibility_timeout_seconds  = each.value.visibility_timeout
  kms_master_key_id           = var.kms_key_arn

  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.workflow_dlq[each.key].arn
    maxReceiveCount     = 3
  })

  tags = merge(local.tags, {
    Name = local.queue_names[each.key]
  })
}

resource "aws_sqs_queue_redrive_allow_policy" "workflow_dlq" {
  for_each = local.workflow_queues

  queue_url = aws_sqs_queue.workflow_dlq[each.key].id

  redrive_allow_policy = jsonencode({
    redrivePermission = "byQueue"
    sourceQueueArns   = [aws_sqs_queue.workflow[each.key].arn]
  })
}
