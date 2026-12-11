resource "aws_cloudwatch_log_group" "answer" {
  name              = "/aws/lambda/${local.answer_function_name}"
  retention_in_days = var.log_retention_days
  kms_key_id        = var.kms_key_arn

  tags = merge(local.tags, {
    Name = "/aws/lambda/${local.answer_function_name}"
  })
}

resource "aws_cloudwatch_log_group" "edge" {
  name              = "/aws/ecs/${local.edge_name}"
  retention_in_days = var.log_retention_days
  kms_key_id        = var.kms_key_arn

  tags = merge(local.tags, {
    Name = "/aws/ecs/${local.edge_name}"
  })
}
