resource "aws_cloudwatch_event_rule" "manifest_processed" {
  name        = "${var.name_prefix}-manifest-processed-${var.env}"
  description = "FileProcessed for a processed manifest (${var.env})"

  event_pattern = jsonencode({
    source      = ["rag.ingestion"]
    detail-type = ["FileProcessed"]
    detail = {
      manifestKey = [{ suffix = "manifest.json" }]
    }
  })

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-manifest-processed-${var.env}"
  })
}

resource "aws_cloudwatch_event_target" "indexing" {
  rule      = aws_cloudwatch_event_rule.manifest_processed.name
  target_id = "rag-indexing"
  arn       = aws_sqs_queue.indexing.arn
}
