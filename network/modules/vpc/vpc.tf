resource "aws_vpc" "main" {
  cidr_block           = var.vpc_cidr
  enable_dns_support   = true
  enable_dns_hostnames = true

  tags = merge(var.tags, {
    Name        = "rag-vpc-${var.env}"
    Environment = var.env
  })
}

# Manages the default security group so it carries no ingress or egress rules.
resource "aws_default_security_group" "default" {
  vpc_id = aws_vpc.main.id

  tags = merge(var.tags, {
    Name = "rag-default-${var.env}"
  })
}
