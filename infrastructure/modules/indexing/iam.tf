locals {
  documents_table_arn = "arn:${data.aws_partition.current.partition}:dynamodb:${data.aws_region.current.region}:${data.aws_caller_identity.current.account_id}:table/${var.documents_table}"
  chunks_table_arn    = aws_dynamodb_table.chunks.arn
  chunks_index_arn    = "${aws_dynamodb_table.chunks.arn}/index/GSI1"
  bedrock_model_arn   = "arn:${data.aws_partition.current.partition}:bedrock:${data.aws_region.current.region}::foundation-model/amazon.titan-embed-text-v2:0"
}

data "aws_iam_policy_document" "lambda_assume_role" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

# Fine-grained access control needs a master principal. Account administrators
# assume this role once to map the writer and retrieve roles; it carries no data
# permissions of its own.
data "aws_iam_policy_document" "opensearch_master_assume_role" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRole"]

    principals {
      type        = "AWS"
      identifiers = ["arn:${data.aws_partition.current.partition}:iam::${data.aws_caller_identity.current.account_id}:root"]
    }
  }
}

# AWS requires these ENI actions for a VPC Lambda; they are the documented
# exception to the no-wildcard-resource rule.
data "aws_iam_policy_document" "eni" {
  statement {
    sid    = "VpcNetworkInterfaces"
    effect = "Allow"

    actions = [
      "ec2:AssignPrivateIpAddresses",
      "ec2:CreateNetworkInterface",
      "ec2:DeleteNetworkInterface",
      "ec2:DescribeNetworkInterfaces",
      "ec2:UnassignPrivateIpAddresses",
    ]

    resources = ["*"]
  }
}

resource "aws_iam_role" "coordinator" {
  name                 = "${var.name_prefix}-indexing-coordinator-${var.env}"
  description          = "Indexing coordinator Lambda execution role (${var.env})"
  assume_role_policy   = data.aws_iam_policy_document.lambda_assume_role.json
  permissions_boundary = var.permission_boundary_arn

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-indexing-coordinator-${var.env}"
  })
}

resource "aws_iam_role" "embedding" {
  name                 = "${var.name_prefix}-embedding-worker-${var.env}"
  description          = "Embedding worker Lambda execution role (${var.env})"
  assume_role_policy   = data.aws_iam_policy_document.lambda_assume_role.json
  permissions_boundary = var.permission_boundary_arn

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-embedding-worker-${var.env}"
  })
}

resource "aws_iam_role" "index_writer" {
  name                 = "${var.name_prefix}-index-writer-${var.env}"
  description          = "Index writer Lambda execution role (${var.env})"
  assume_role_policy   = data.aws_iam_policy_document.lambda_assume_role.json
  permissions_boundary = var.permission_boundary_arn

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-index-writer-${var.env}"
  })
}

resource "aws_iam_role" "opensearch_master" {
  name                 = "${var.name_prefix}-opensearch-master-${var.env}"
  description          = "OpenSearch fine-grained access control master (${var.env})"
  assume_role_policy   = data.aws_iam_policy_document.opensearch_master_assume_role.json
  permissions_boundary = var.permission_boundary_arn

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-opensearch-master-${var.env}"
  })
}

data "aws_iam_policy_document" "coordinator" {
  statement {
    sid       = "WriteOwnLogs"
    effect    = "Allow"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.coordinator.arn}:*"]
  }

  statement {
    sid    = "ConsumeIndexingQueue"
    effect = "Allow"
    actions = [
      "sqs:ChangeMessageVisibility",
      "sqs:DeleteMessage",
      "sqs:GetQueueAttributes",
      "sqs:ReceiveMessage",
    ]
    resources = [aws_sqs_queue.indexing.arn]
  }

  statement {
    sid       = "SendEmbeddingJobs"
    effect    = "Allow"
    actions   = ["sqs:SendMessage"]
    resources = [aws_sqs_queue.embedding.arn]
  }

  statement {
    sid       = "DocumentsTable"
    effect    = "Allow"
    actions   = ["dynamodb:GetItem", "dynamodb:UpdateItem"]
    resources = [local.documents_table_arn]
  }

  statement {
    sid       = "ReadProcessedObjects"
    effect    = "Allow"
    actions   = ["s3:GetObject"]
    resources = ["${var.processed_bucket_arn}/processed/*"]
  }

  statement {
    sid    = "SharedKey"
    effect = "Allow"
    actions = [
      "kms:Decrypt",
      "kms:DescribeKey",
      "kms:GenerateDataKey*",
    ]
    resources = [var.kms_key_arn]
  }

  source_policy_documents = [data.aws_iam_policy_document.eni.json]
}

data "aws_iam_policy_document" "embedding" {
  statement {
    sid       = "WriteOwnLogs"
    effect    = "Allow"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.embedding.arn}:*"]
  }

  statement {
    sid    = "ConsumeEmbeddingQueue"
    effect = "Allow"
    actions = [
      "sqs:ChangeMessageVisibility",
      "sqs:DeleteMessage",
      "sqs:GetQueueAttributes",
      "sqs:ReceiveMessage",
    ]
    resources = [aws_sqs_queue.embedding.arn]
  }

  statement {
    sid       = "SendIndexWriteJobs"
    effect    = "Allow"
    actions   = ["sqs:SendMessage"]
    resources = [aws_sqs_queue.index_writer.arn]
  }

  statement {
    sid       = "ReadEmbeddingCache"
    effect    = "Allow"
    actions   = ["dynamodb:GetItem"]
    resources = [local.chunks_table_arn]

    condition {
      test     = "ForAllValues:StringLike"
      variable = "dynamodb:LeadingKeys"
      values   = ["EMB#*"]
    }
  }

  statement {
    sid       = "WriteEmbeddingCache"
    effect    = "Allow"
    actions   = ["dynamodb:PutItem"]
    resources = [local.chunks_table_arn]

    condition {
      test     = "ForAllValues:StringLike"
      variable = "dynamodb:LeadingKeys"
      values   = ["EMB#*"]
    }
  }

  statement {
    sid       = "ReadProcessedObjects"
    effect    = "Allow"
    actions   = ["s3:GetObject"]
    resources = ["${var.processed_bucket_arn}/processed/*"]
  }

  statement {
    sid       = "InvokeTitanEmbedding"
    effect    = "Allow"
    actions   = ["bedrock:InvokeModel"]
    resources = [local.bedrock_model_arn]
  }

  statement {
    sid    = "SharedKey"
    effect = "Allow"
    actions = [
      "kms:Decrypt",
      "kms:DescribeKey",
      "kms:GenerateDataKey*",
    ]
    resources = [var.kms_key_arn]
  }

  source_policy_documents = [data.aws_iam_policy_document.eni.json]
}

data "aws_iam_policy_document" "index_writer" {
  statement {
    sid       = "WriteOwnLogs"
    effect    = "Allow"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.index_writer.arn}:*"]
  }

  statement {
    sid    = "ConsumeIndexWriterQueue"
    effect = "Allow"
    actions = [
      "sqs:ChangeMessageVisibility",
      "sqs:DeleteMessage",
      "sqs:GetQueueAttributes",
      "sqs:ReceiveMessage",
    ]
    resources = [aws_sqs_queue.index_writer.arn]
  }

  statement {
    sid       = "ReadEmbeddingCache"
    effect    = "Allow"
    actions   = ["dynamodb:GetItem"]
    resources = [local.chunks_table_arn]

    condition {
      test     = "ForAllValues:StringLike"
      variable = "dynamodb:LeadingKeys"
      values   = ["EMB#*"]
    }
  }

  statement {
    sid       = "WriteChunkItems"
    effect    = "Allow"
    actions   = ["dynamodb:PutItem", "dynamodb:DeleteItem"]
    resources = [local.chunks_table_arn]

    condition {
      test     = "ForAllValues:StringLike"
      variable = "dynamodb:LeadingKeys"
      values   = ["C#*"]
    }
  }

  # BatchWriteItem does not support the LeadingKeys condition; the upsert and the
  # old-version delete are scoped by the table ARN only.
  statement {
    sid       = "BatchWriteChunkItems"
    effect    = "Allow"
    actions   = ["dynamodb:BatchWriteItem"]
    resources = [local.chunks_table_arn]
  }

  statement {
    sid       = "QueryOldVersions"
    effect    = "Allow"
    actions   = ["dynamodb:Query"]
    resources = [local.chunks_index_arn]
  }

  statement {
    sid       = "ScanForRebuild"
    effect    = "Allow"
    actions   = ["dynamodb:Scan"]
    resources = [local.chunks_table_arn]
  }

  statement {
    sid       = "DocumentsTable"
    effect    = "Allow"
    actions   = ["dynamodb:GetItem", "dynamodb:UpdateItem"]
    resources = [local.documents_table_arn]
  }

  statement {
    sid       = "ReadProcessedObjects"
    effect    = "Allow"
    actions   = ["s3:GetObject"]
    resources = ["${var.processed_bucket_arn}/processed/*"]
  }

  statement {
    sid    = "WriteChunksIndex"
    effect = "Allow"
    actions = [
      "es:ESHttpGet",
      "es:ESHttpHead",
      "es:ESHttpPost",
      "es:ESHttpPut",
      "es:ESHttpDelete",
    ]
    resources = ["${local.opensearch_domain_arn}/rag-chunks*"]
  }

  statement {
    sid    = "SharedKey"
    effect = "Allow"
    actions = [
      "kms:Decrypt",
      "kms:DescribeKey",
      "kms:GenerateDataKey*",
    ]
    resources = [var.kms_key_arn]
  }

  source_policy_documents = [data.aws_iam_policy_document.eni.json]
}

resource "aws_iam_policy" "coordinator" {
  name        = "${var.name_prefix}-indexing-coordinator-${var.env}"
  description = "Least-privilege indexing coordinator access (${var.env})"
  policy      = data.aws_iam_policy_document.coordinator.json

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-indexing-coordinator-${var.env}"
  })
}

resource "aws_iam_policy" "embedding" {
  name        = "${var.name_prefix}-embedding-worker-${var.env}"
  description = "Least-privilege embedding worker access (${var.env})"
  policy      = data.aws_iam_policy_document.embedding.json

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-embedding-worker-${var.env}"
  })
}

resource "aws_iam_policy" "index_writer" {
  name        = "${var.name_prefix}-index-writer-${var.env}"
  description = "Least-privilege index writer access (${var.env})"
  policy      = data.aws_iam_policy_document.index_writer.json

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-index-writer-${var.env}"
  })
}

resource "aws_iam_role_policy_attachment" "coordinator" {
  role       = aws_iam_role.coordinator.name
  policy_arn = aws_iam_policy.coordinator.arn
}

resource "aws_iam_role_policy_attachment" "embedding" {
  role       = aws_iam_role.embedding.name
  policy_arn = aws_iam_policy.embedding.arn
}

resource "aws_iam_role_policy_attachment" "index_writer" {
  role       = aws_iam_role.index_writer.name
  policy_arn = aws_iam_policy.index_writer.arn
}
