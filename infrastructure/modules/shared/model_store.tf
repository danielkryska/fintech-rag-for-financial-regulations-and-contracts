# Versioned, signed classifier artifacts: active.json at the root and one
# directory per model (guard/, nli/, risk/). Every version is kept because audit
# records refer to it.
resource "aws_s3_bucket" "classifier_models" {
  bucket = "${var.name_prefix}-classifier-models-${var.env}"

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-classifier-models-${var.env}"
  })
}

resource "aws_s3_bucket_versioning" "classifier_models" {
  bucket = aws_s3_bucket.classifier_models.id

  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "classifier_models" {
  bucket = aws_s3_bucket.classifier_models.id

  rule {
    apply_server_side_encryption_by_default {
      kms_master_key_id = aws_kms_key.main.arn
      sse_algorithm     = "aws:kms"
    }
    bucket_key_enabled = true
  }
}

resource "aws_s3_bucket_public_access_block" "classifier_models" {
  bucket = aws_s3_bucket.classifier_models.id

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

data "aws_iam_policy_document" "classifier_models" {
  statement {
    sid    = "DenyInsecureTransport"
    effect = "Deny"

    principals {
      type        = "*"
      identifiers = ["*"]
    }

    actions = ["s3:*"]

    resources = [
      aws_s3_bucket.classifier_models.arn,
      "${aws_s3_bucket.classifier_models.arn}/*",
    ]

    condition {
      test     = "Bool"
      variable = "aws:SecureTransport"
      values   = ["false"]
    }
  }

  dynamic "statement" {
    for_each = var.enforce_vpce && var.s3_vpc_endpoint_id != "" ? [1] : []

    content {
      sid    = "DenyNonVpceAccess"
      effect = "Deny"

      principals {
        type        = "*"
        identifiers = ["*"]
      }

      actions = ["s3:*"]

      resources = [
        aws_s3_bucket.classifier_models.arn,
        "${aws_s3_bucket.classifier_models.arn}/*",
      ]

      condition {
        test     = "StringNotEquals"
        variable = "aws:SourceVpce"
        values   = [var.s3_vpc_endpoint_id]
      }
    }
  }
}

resource "aws_s3_bucket_policy" "classifier_models" {
  bucket = aws_s3_bucket.classifier_models.id
  policy = data.aws_iam_policy_document.classifier_models.json
}

resource "aws_s3_bucket_logging" "classifier_models" {
  bucket = aws_s3_bucket.classifier_models.id

  target_bucket = aws_s3_bucket.access_logs.id
  target_prefix = "classifier-models/"
}
