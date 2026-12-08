resource "aws_cloudwatch_log_group" "coordinator" {
  name              = "/aws/lambda/${var.name_prefix}-indexing-coordinator-${var.env}"
  retention_in_days = var.log_retention_days
  kms_key_id        = var.kms_key_arn

  tags = merge(local.tags, {
    Name = "/aws/lambda/${var.name_prefix}-indexing-coordinator-${var.env}"
  })
}

resource "aws_cloudwatch_log_group" "embedding" {
  name              = "/aws/lambda/${var.name_prefix}-embedding-worker-${var.env}"
  retention_in_days = var.log_retention_days
  kms_key_id        = var.kms_key_arn

  tags = merge(local.tags, {
    Name = "/aws/lambda/${var.name_prefix}-embedding-worker-${var.env}"
  })
}

resource "aws_cloudwatch_log_group" "index_writer" {
  name              = "/aws/lambda/${var.name_prefix}-index-writer-${var.env}"
  retention_in_days = var.log_retention_days
  kms_key_id        = var.kms_key_arn

  tags = merge(local.tags, {
    Name = "/aws/lambda/${var.name_prefix}-index-writer-${var.env}"
  })
}
