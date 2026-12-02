# One private route table per AZ. There is no internet gateway and no NAT route;
# the only routes are the automatic local route and the gateway-endpoint routes
# that aws_vpc_endpoint adds below.
resource "aws_route_table" "main" {
  count = length(var.availability_zones)

  vpc_id = aws_vpc.main.id

  tags = merge(var.tags, {
    Name        = "rag-rt-${var.env}-${count.index + 1}"
    Environment = var.env
  })
}

resource "aws_route_table_association" "app" {
  count = length(var.availability_zones)

  subnet_id      = aws_subnet.app[count.index].id
  route_table_id = aws_route_table.main[count.index].id
}

resource "aws_route_table_association" "data" {
  count = length(var.availability_zones)

  subnet_id      = aws_subnet.data[count.index].id
  route_table_id = aws_route_table.main[count.index].id
}

resource "aws_route_table_association" "endpoints" {
  count = length(var.availability_zones)

  subnet_id      = aws_subnet.endpoints[count.index].id
  route_table_id = aws_route_table.main[count.index].id
}
