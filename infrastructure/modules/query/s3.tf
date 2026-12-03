resource "aws_s3_bucket" "raw_docs" {
  bucket = "${var.name_prefix}-raw-docs-${var.env}"

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-raw-docs-${var.env}"
  })
}

resource "aws_s3_bucket_versioning" "raw_docs" {
  bucket = aws_s3_bucket.raw_docs.id

  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "raw_docs" {
  bucket = aws_s3_bucket.raw_docs.id

  rule {
    apply_server_side_encryption_by_default {
      kms_master_key_id = var.kms_key_arn
      sse_algorithm     = "aws:kms"
    }
    bucket_key_enabled = true
  }
}

resource "aws_s3_bucket_public_access_block" "raw_docs" {
  bucket = aws_s3_bucket.raw_docs.id

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

# The browser PUTs directly to this bucket with the presigned URL.
resource "aws_s3_bucket_cors_configuration" "raw_docs" {
  bucket = aws_s3_bucket.raw_docs.id

  cors_rule {
    allowed_headers = ["content-type", "x-amz-meta-sha256"]
    allowed_methods = ["PUT"]
    allowed_origins = [var.cors_allow_origin]
    expose_headers  = ["ETag"]
    max_age_seconds = 3000
  }
}

resource "aws_s3_bucket_notification" "raw_docs" {
  bucket      = aws_s3_bucket.raw_docs.id
  eventbridge = true
}

data "aws_iam_policy_document" "raw_docs" {
  statement {
    sid    = "DenyInsecureTransport"
    effect = "Deny"

    principals {
      type        = "*"
      identifiers = ["*"]
    }

    actions = ["s3:*"]

    resources = [
      aws_s3_bucket.raw_docs.arn,
      "${aws_s3_bucket.raw_docs.arn}/*",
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
        aws_s3_bucket.raw_docs.arn,
        "${aws_s3_bucket.raw_docs.arn}/*",
      ]

      condition {
        test     = "StringNotEquals"
        variable = "aws:SourceVpce"
        values   = [var.s3_vpc_endpoint_id]
      }
    }
  }
}

resource "aws_s3_bucket_policy" "raw_docs" {
  bucket = aws_s3_bucket.raw_docs.id
  policy = data.aws_iam_policy_document.raw_docs.json
}

resource "aws_s3_bucket_logging" "raw_docs" {
  bucket = aws_s3_bucket.raw_docs.id

  target_bucket = var.access_logs_bucket
  target_prefix = "raw/"
}
