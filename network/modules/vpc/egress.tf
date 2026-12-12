locals {
  llm_egress_count = var.env == "prod" ? length(var.availability_zones) : 0
}

# The single internet path (SECURITY.md "LLM API egress"): a dedicated public
# subnet holds the NAT gateway, and only the private LLM subnets route through
# it. Every other subnet keeps the route table with no default route, so no
# other component can leave the VPC. The answer and retrieve security groups
# restrict the destination to the approved LLM CIDRs.
resource "aws_internet_gateway" "llm_egress" {
  count = var.env == "prod" ? 1 : 0

  vpc_id = aws_vpc.main.id

  tags = merge(var.tags, {
    Name        = "rag-llm-egress-igw-${var.env}"
    Environment = var.env
  })
}

resource "aws_subnet" "llm_egress_public" {
  count = local.llm_egress_count

  vpc_id                  = aws_vpc.main.id
  cidr_block              = cidrsubnet(var.vpc_cidr, 8, 96 + count.index)
  availability_zone       = var.availability_zones[count.index]
  map_public_ip_on_launch = false

  tags = merge(var.tags, {
    Name        = "rag-llm-egress-public-${var.env}-${count.index + 1}"
    Tier        = "llm-egress-public"
    Environment = var.env
  })
}

resource "aws_subnet" "llm_egress_private" {
  count = local.llm_egress_count

  vpc_id                  = aws_vpc.main.id
  cidr_block              = cidrsubnet(var.vpc_cidr, 8, 112 + count.index)
  availability_zone       = var.availability_zones[count.index]
  map_public_ip_on_launch = false

  tags = merge(var.tags, {
    Name        = "rag-llm-egress-${var.env}-${count.index + 1}"
    Tier        = "llm-egress"
    Environment = var.env
  })
}

resource "aws_eip" "llm_egress" {
  count = local.llm_egress_count

  domain = "vpc"

  tags = merge(var.tags, {
    Name        = "rag-llm-egress-nat-${var.env}-${count.index + 1}"
    Environment = var.env
  })
}

resource "aws_nat_gateway" "llm_egress" {
  count = local.llm_egress_count

  allocation_id     = aws_eip.llm_egress[count.index].id
  subnet_id         = aws_subnet.llm_egress_public[count.index].id
  connectivity_type = "public"

  tags = merge(var.tags, {
    Name        = "rag-llm-egress-nat-${var.env}-${count.index + 1}"
    Environment = var.env
  })

  depends_on = [aws_internet_gateway.llm_egress]
}

resource "aws_route_table" "llm_egress_public" {
  count = local.llm_egress_count

  vpc_id = aws_vpc.main.id

  tags = merge(var.tags, {
    Name        = "rag-llm-egress-public-rt-${var.env}-${count.index + 1}"
    Environment = var.env
  })
}

resource "aws_route" "llm_egress_public_internet" {
  count = local.llm_egress_count

  route_table_id         = aws_route_table.llm_egress_public[count.index].id
  destination_cidr_block = "0.0.0.0/0"
  gateway_id             = aws_internet_gateway.llm_egress[0].id
}

resource "aws_route_table_association" "llm_egress_public" {
  count = local.llm_egress_count

  subnet_id      = aws_subnet.llm_egress_public[count.index].id
  route_table_id = aws_route_table.llm_egress_public[count.index].id
}

resource "aws_route_table" "llm_egress_private" {
  count = local.llm_egress_count

  vpc_id = aws_vpc.main.id

  tags = merge(var.tags, {
    Name        = "rag-llm-egress-rt-${var.env}-${count.index + 1}"
    Environment = var.env
  })
}

resource "aws_route" "llm_egress_private_nat" {
  count = local.llm_egress_count

  route_table_id         = aws_route_table.llm_egress_private[count.index].id
  destination_cidr_block = "0.0.0.0/0"
  nat_gateway_id         = aws_nat_gateway.llm_egress[count.index].id
}

resource "aws_route_table_association" "llm_egress_private" {
  count = local.llm_egress_count

  subnet_id      = aws_subnet.llm_egress_private[count.index].id
  route_table_id = aws_route_table.llm_egress_private[count.index].id
}
