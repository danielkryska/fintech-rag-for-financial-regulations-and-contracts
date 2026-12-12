# One private route table per AZ for the app, data, and endpoint subnets, none
# with a default route. Production adds two LLM-egress route tables in egress.tf:
# a public one (0.0.0.0/0 to the internet gateway) and a private one (0.0.0.0/0
# to the NAT gateway), associated only with the LLM-egress subnets. Local adds
# neither.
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
