# Document metadata is the source of truth for the files slice.
# PK docId / SK v<version>; GSI1 tenant/updatedAt for the Files page.
resource "aws_dynamodb_table" "documents" {
  name         = "${var.name_prefix}-documents-${var.env}"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "PK"
  range_key    = "SK"

  attribute {
    name = "PK"
    type = "S"
  }

  attribute {
    name = "SK"
    type = "S"
  }

  attribute {
    name = "GSI1PK"
    type = "S"
  }

  attribute {
    name = "GSI1SK"
    type = "S"
  }

  global_secondary_index {
    name = "GSI1"

    key_schema {
      attribute_name = "GSI1PK"
      key_type       = "HASH"
    }

    key_schema {
      attribute_name = "GSI1SK"
      key_type       = "RANGE"
    }

    projection_type = "ALL"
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
    Name = "${var.name_prefix}-documents-${var.env}"
  })
}

# PK is the msgId value. The edge reads it strongly consistently to check the
# stream belongs to the asker; the TTL is one day.
resource "aws_dynamodb_table" "questions" {
  name         = var.questions_table_name
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "PK"

  attribute {
    name = "PK"
    type = "S"
  }

  ttl {
    attribute_name = "expiresAt"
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
    Name = var.questions_table_name
  })
}

# PK is U#<tenant>#<user>, T#<tenant>, or M#<msgId> for the idempotent usage marker.
resource "aws_dynamodb_table" "quota" {
  name         = var.quota_table_name
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "PK"

  attribute {
    name = "PK"
    type = "S"
  }

  ttl {
    attribute_name = "expiresAt"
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
    Name = var.quota_table_name
  })
}

# Versioned static glossary: one item per acronym at a fixed version.
resource "aws_dynamodb_table" "glossary" {
  name         = var.glossary_table_name
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "version"
  range_key    = "acronym"

  attribute {
    name = "version"
    type = "N"
  }

  attribute {
    name = "acronym"
    type = "S"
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
    Name = var.glossary_table_name
  })
}

resource "aws_dynamodb_table" "feedback" {
  name         = var.feedback_table_name
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "PK"
  range_key    = "SK"

  attribute {
    name = "PK"
    type = "S"
  }

  attribute {
    name = "SK"
    type = "S"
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
    Name = var.feedback_table_name
  })
}
