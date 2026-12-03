resource "aws_ecs_cluster" "main" {
  name = "${var.name_prefix}-${var.env}"

  setting {
    name  = "containerInsights"
    value = "enabled"
  }

  tags = merge(local.tags, {
    Name = "${var.name_prefix}-${var.env}"
  })
}
