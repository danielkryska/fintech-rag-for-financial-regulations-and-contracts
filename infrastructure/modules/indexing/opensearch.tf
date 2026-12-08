# Production creates the VPC OpenSearch domain. Locally the compose
# `opensearch` container is the realisation (security plugin disabled, DECISIONS
# A16), so no managed domain is created and `make tf-apply` stays free; client
# SigV4 signing is deferred to the first AWS deployment (docs/v1-scope.md).
locals {
  opensearch_domain_name = "${var.name_prefix}-opensearch-${var.env}"
  opensearch_domain_arn  = "arn:${data.aws_partition.current.partition}:es:${data.aws_region.current.region}:${data.aws_caller_identity.current.account_id}:domain/${local.opensearch_domain_name}"
}

data "aws_iam_policy_document" "opensearch_access" {
  statement {
    sid    = "IndexWriterWrite"
    effect = "Allow"

    principals {
      type        = "AWS"
      identifiers = [aws_iam_role.index_writer.arn]
    }

    actions = [
      "es:ESHttpGet",
      "es:ESHttpHead",
      "es:ESHttpPost",
      "es:ESHttpPut",
      "es:ESHttpDelete",
    ]

    resources = ["${local.opensearch_domain_arn}/rag-chunks*"]
  }

  dynamic "statement" {
    for_each = var.retrieve_role_arn == "" ? [] : [var.retrieve_role_arn]

    content {
      sid    = "RetrieveRead"
      effect = "Allow"

      principals {
        type        = "AWS"
        identifiers = [statement.value]
      }

      actions = [
        "es:ESHttpGet",
        "es:ESHttpHead",
        "es:ESHttpPost",
      ]

      resources = ["${local.opensearch_domain_arn}/rag-chunks*"]
    }
  }
}

resource "aws_opensearch_domain" "chunks" {
  count = var.emulator ? 0 : 1

  domain_name    = local.opensearch_domain_name
  engine_version = "OpenSearch_2.19"

  cluster_config {
    instance_type          = "r7g.large.search"
    instance_count         = 3
    zone_awareness_enabled = true

    zone_awareness_config {
      availability_zone_count = 3
    }
  }

  ebs_options {
    ebs_enabled = true
    volume_type = "gp3"
    volume_size = 100
  }

  vpc_options {
    subnet_ids         = var.data_subnet_ids
    security_group_ids = [aws_security_group.opensearch.id]
  }

  encrypt_at_rest {
    enabled    = true
    kms_key_id = var.kms_key_arn
  }

  node_to_node_encryption {
    enabled = true
  }

  domain_endpoint_options {
    enforce_https       = true
    tls_security_policy = "Policy-Min-TLS-1-2-PFS-2023-10"
  }

  advanced_security_options {
    enabled                        = true
    anonymous_auth_enabled         = false
    internal_user_database_enabled = false

    master_user_options {
      master_user_arn = aws_iam_role.opensearch_master.arn
    }
  }

  access_policies = data.aws_iam_policy_document.opensearch_access.json

  tags = merge(local.tags, {
    Name = local.opensearch_domain_name
  })
}
