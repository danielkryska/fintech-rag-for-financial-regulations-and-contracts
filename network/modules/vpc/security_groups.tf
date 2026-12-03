resource "aws_security_group" "endpoints" {
  name        = "rag-endpoint-${var.env}"
  description = "HTTPS access to VPC interface endpoints"
  vpc_id      = aws_vpc.main.id

  dynamic "ingress" {
    for_each = var.endpoint_client_security_group_ids
    content {
      description     = "HTTPS from an application security group"
      protocol        = "tcp"
      from_port       = 443
      to_port         = 443
      security_groups = [ingress.value]
    }
  }

  # No egress rules: endpoint responses use the existing connection.

  tags = merge(var.tags, {
    Name        = "rag-endpoint-${var.env}"
    Environment = var.env
  })
}
