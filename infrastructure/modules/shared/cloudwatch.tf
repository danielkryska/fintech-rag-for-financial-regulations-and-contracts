resource "aws_cloudwatch_log_group" "main" {
  name              = "/${var.name_prefix}/${var.env}"
  retention_in_days = var.log_retention_days
  kms_key_id        = aws_kms_key.main.arn

  tags = merge(local.tags, {
    Name = "/${var.name_prefix}/${var.env}"
  })
}
