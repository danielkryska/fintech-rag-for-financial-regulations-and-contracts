locals {
  tags = merge(var.tags, {
    Environment = var.env
  })
}

resource "aws_kms_key" "state" {
  description             = "Terraform state bucket key (${var.env})"
  deletion_window_in_days = 7
  enable_key_rotation     = true

  tags = merge(local.tags, {
    Name = "rag-tfstate-${var.env}"
  })
}

resource "aws_kms_alias" "state" {
  name          = var.kms_alias
  target_key_id = aws_kms_key.state.key_id
}
