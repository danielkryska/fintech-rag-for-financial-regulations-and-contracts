resource "aws_subnet" "app" {
  count = length(var.availability_zones)

  vpc_id                  = aws_vpc.main.id
  cidr_block              = var.app_subnet_cidrs[count.index]
  availability_zone       = var.availability_zones[count.index]
  map_public_ip_on_launch = false

  tags = merge(var.tags, {
    Name        = "rag-app-${var.env}-${count.index + 1}"
    Tier        = "app"
    Environment = var.env
  })
}

resource "aws_subnet" "data" {
  count = length(var.availability_zones)

  vpc_id                  = aws_vpc.main.id
  cidr_block              = var.data_subnet_cidrs[count.index]
  availability_zone       = var.availability_zones[count.index]
  map_public_ip_on_launch = false

  tags = merge(var.tags, {
    Name        = "rag-data-${var.env}-${count.index + 1}"
    Tier        = "data"
    Environment = var.env
  })
}

resource "aws_subnet" "endpoints" {
  count = length(var.availability_zones)

  vpc_id                  = aws_vpc.main.id
  cidr_block              = var.endpoint_subnet_cidrs[count.index]
  availability_zone       = var.availability_zones[count.index]
  map_public_ip_on_launch = false

  tags = merge(var.tags, {
    Name        = "rag-endpoints-${var.env}-${count.index + 1}"
    Tier        = "endpoints"
    Environment = var.env
  })
}
