# Local MiniStack runs the Lambda in-process, so these groups encode the prod
# topology only (ADR-0008, SECURITY.md): HTTPS to the endpoints and, for the
# index writer, to the OpenSearch domain.
resource "aws_security_group" "coordinator" {
  name        = "${var.name_prefix}-indexing-coordinator-${var.env}"
  description = "Indexing coordinator egress to VPC endpoints (${var.env})"
  vpc_id      = var.vpc_id

  egress {
    description     = "HTTPS to VPC interface endpoints"
    from_port       = 443
    to_port         = 443
    protocol        = "tcp"
    security_groups = [var.endpoint_security_group_id]
  }

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-indexing-coordinator-${var.env}"
  })
}

resource "aws_security_group" "embedding" {
  name        = "${var.name_prefix}-embedding-worker-${var.env}"
  description = "Embedding worker egress to VPC endpoints (${var.env})"
  vpc_id      = var.vpc_id

  egress {
    description     = "HTTPS to VPC interface endpoints"
    from_port       = 443
    to_port         = 443
    protocol        = "tcp"
    security_groups = [var.endpoint_security_group_id]
  }

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-embedding-worker-${var.env}"
  })
}

resource "aws_security_group" "index_writer" {
  name        = "${var.name_prefix}-index-writer-${var.env}"
  description = "Index writer egress to VPC endpoints and OpenSearch (${var.env})"
  vpc_id      = var.vpc_id

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-index-writer-${var.env}"
  })
}

resource "aws_security_group_rule" "index_writer_to_endpoints" {
  type                     = "egress"
  description              = "HTTPS to VPC interface endpoints"
  security_group_id        = aws_security_group.index_writer.id
  source_security_group_id = var.endpoint_security_group_id
  from_port                = 443
  to_port                  = 443
  protocol                 = "tcp"
}

resource "aws_security_group_rule" "index_writer_to_opensearch" {
  type                     = "egress"
  description              = "HTTPS to the OpenSearch domain"
  security_group_id        = aws_security_group.index_writer.id
  source_security_group_id = aws_security_group.opensearch.id
  from_port                = 443
  to_port                  = 443
  protocol                 = "tcp"
}

resource "aws_security_group_rule" "endpoint_from_coordinator" {
  type                     = "ingress"
  description              = "HTTPS from the indexing coordinator"
  security_group_id        = var.endpoint_security_group_id
  source_security_group_id = aws_security_group.coordinator.id
  from_port                = 443
  to_port                  = 443
  protocol                 = "tcp"
}

resource "aws_security_group_rule" "endpoint_from_embedding" {
  type                     = "ingress"
  description              = "HTTPS from the embedding worker"
  security_group_id        = var.endpoint_security_group_id
  source_security_group_id = aws_security_group.embedding.id
  from_port                = 443
  to_port                  = 443
  protocol                 = "tcp"
}

resource "aws_security_group_rule" "endpoint_from_index_writer" {
  type                     = "ingress"
  description              = "HTTPS from the index writer"
  security_group_id        = var.endpoint_security_group_id
  source_security_group_id = aws_security_group.index_writer.id
  from_port                = 443
  to_port                  = 443
  protocol                 = "tcp"
}

resource "aws_security_group" "opensearch" {
  name        = "${var.name_prefix}-opensearch-${var.env}"
  description = "OpenSearch domain access (${var.env})"
  vpc_id      = var.vpc_id

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-opensearch-${var.env}"
  })
}

resource "aws_security_group_rule" "retrieve_to_opensearch_ingress" {
  count = var.retrieve_access_enabled ? 1 : 0

  type                     = "ingress"
  description              = "HTTPS from the retrieve worker"
  security_group_id        = aws_security_group.opensearch.id
  source_security_group_id = var.retrieve_security_group_id
  from_port                = 443
  to_port                  = 443
  protocol                 = "tcp"
}

resource "aws_security_group_rule" "opensearch_self_egress" {
  type              = "egress"
  description       = "HTTPS between domain nodes"
  security_group_id = aws_security_group.opensearch.id
  self              = true
  from_port         = 443
  to_port           = 443
  protocol          = "tcp"
}

resource "aws_security_group_rule" "opensearch_from_index_writer" {
  type                     = "ingress"
  description              = "HTTPS from the index writer"
  security_group_id        = aws_security_group.opensearch.id
  source_security_group_id = aws_security_group.index_writer.id
  from_port                = 443
  to_port                  = 443
  protocol                 = "tcp"
}

resource "aws_security_group_rule" "retrieve_to_opensearch" {
  count = var.retrieve_access_enabled ? 1 : 0

  type                     = "egress"
  description              = "HTTPS to the OpenSearch domain"
  security_group_id        = var.retrieve_security_group_id
  source_security_group_id = aws_security_group.opensearch.id
  from_port                = 443
  to_port                  = 443
  protocol                 = "tcp"
}
