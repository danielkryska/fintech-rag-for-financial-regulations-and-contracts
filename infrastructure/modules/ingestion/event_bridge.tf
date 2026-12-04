locals {
  file_reg_queue_arn = "arn:${data.aws_partition.current.partition}:sqs:${data.aws_region.current.region}:${data.aws_caller_identity.current.account_id}:${var.file_reg_queue_name}"
}

resource "aws_cloudwatch_event_rule" "raw_docs_created" {
  name        = "${var.name_prefix}-raw-docs-created-${var.env}"
  description = "S3 Object Created for raw/ documents (${var.env})"

  event_pattern = jsonencode({
    source      = ["aws.s3"]
    detail-type = ["Object Created"]
    detail = {
      bucket = {
        name = [var.raw_docs_bucket]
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
  arn       = local.file_reg_queue_arn
}
