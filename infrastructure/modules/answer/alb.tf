resource "aws_lb" "edge" {
  count = var.emulator ? 0 : 1

  name               = local.edge_name
  internal           = true
  load_balancer_type = "application"
  security_groups    = [aws_security_group.alb.id]
  subnets            = var.ecs_subnet_ids

  enable_deletion_protection = var.env == "prod"

  # An SSE response can stay open for the whole answer; the 60 s default would
  # cut long streams even though the edge sends keepalives every 10 s.
  idle_timeout = 3600

  tags = merge(local.tags, {
    Name = local.edge_name
  })
}

resource "aws_lb_target_group" "edge" {
  count = var.emulator ? 0 : 1

  name        = local.edge_name
  port        = local.edge_container_port
  protocol    = "HTTP"
  target_type = "ip"
  vpc_id      = var.vpc_id

  deregistration_delay = 30

  health_check {
    enabled             = true
    protocol            = "TCP"
    port                = "traffic-port"
    healthy_threshold   = 2
    unhealthy_threshold = 2
    interval            = 15
    timeout             = 5
  }

  tags = merge(local.tags, {
    Name = local.edge_name
  })
}

resource "aws_lb_listener" "edge" {
  count = var.emulator || var.edge_certificate_arn == "" ? 0 : 1

  load_balancer_arn = aws_lb.edge[0].arn
  port              = 443
  protocol          = "HTTPS"
  ssl_policy        = "ELBSecurityPolicy-TLS13-1-2-2021-06"
  certificate_arn   = var.edge_certificate_arn

  default_action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.edge[0].arn
  }

  tags = merge(local.tags, {
    Name = local.edge_name
  })
}
