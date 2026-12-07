locals {
  tags = merge(var.tags, {
    Environment = var.env
  })
}

data "aws_partition" "current" {}
data "aws_caller_identity" "current" {}
data "aws_region" "current" {}
