resource "aws_dynamodb_table" "temp_meta" {
  name         = "${var.name_prefix}-temp-meta-${var.env}"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "PK"

  attribute {
    name = "PK"
    type = "S"
  }

  ttl {
    attribute_name = "ttl"
    enabled        = true
  }

  server_side_encryption {
    enabled     = true
    kms_key_arn = var.kms_key_arn
  }

  point_in_time_recovery {
    enabled = true
  }

  deletion_protection_enabled = var.env == "prod"

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-temp-meta-${var.env}"
  })
}
