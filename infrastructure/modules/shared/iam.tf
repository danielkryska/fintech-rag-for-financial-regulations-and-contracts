data "aws_iam_policy_document" "boundary" {
  statement {
    sid       = "DenyIamAndOrganizations"
    effect    = "Deny"
    actions   = ["iam:*", "organizations:*"]
    resources = ["*"]
  }

  statement {
    sid       = "DenyKeyDeletion"
    effect    = "Deny"
    actions   = ["kms:ScheduleKeyDeletion"]
    resources = ["*"]
  }

  statement {
    sid           = "DenyNonRagS3"
    effect        = "Deny"
    actions       = ["s3:*"]
    not_resources = ["arn:aws:s3:::rag-*", "arn:aws:s3:::rag-*/*"]
  }

  statement {
    sid           = "DenyNonRagDynamoDB"
    effect        = "Deny"
    actions       = ["dynamodb:*"]
    not_resources = ["arn:aws:dynamodb:*:*:table/rag-*", "arn:aws:dynamodb:*:*:table/rag-*/index/*"]
  }
}

resource "aws_iam_policy" "boundary" {
  name        = "${var.name_prefix}-boundary-${var.env}"
  description = "Permission boundary for every ${var.name_prefix} role (${var.env})"
  policy      = data.aws_iam_policy_document.boundary.json

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-boundary-${var.env}"
  })
}
