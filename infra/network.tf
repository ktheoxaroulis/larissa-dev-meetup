# No internet for the AI's code.
#
# Without an egress connector, AWS gives every MicroVM public internet access
# (and an empty egressNetworkConnectors list changes nothing: tests/egress_test.py).
# So the table VMs send their outbound traffic into this VPC, which has
#   - no internet gateway, no NAT, no routes out: nowhere to go
#   - no DNS resolver (enable_dns_support = false): no DNS exfiltration either
#   - a security group with no rules at all: Terraform removes AWS's default
#     "allow all outbound" rule because we declare no egress block
# Inbound traffic (orchestrator -> VM over HTTPS) uses the HTTP_INGRESS connector
# and is not affected. VPC, subnets, security group and ENIs cost nothing.

data "aws_availability_zones" "here" {
  state = "available"
}

resource "aws_vpc" "sandbox" {
  cidr_block           = "10.42.0.0/24"
  enable_dns_support   = false
  enable_dns_hostnames = false
  tags                 = { Name = "${local.name}-sandbox-no-internet" }
}

resource "aws_subnet" "sandbox" {
  count             = 2
  vpc_id            = aws_vpc.sandbox.id
  cidr_block        = cidrsubnet(aws_vpc.sandbox.cidr_block, 2, count.index)
  availability_zone = data.aws_availability_zones.here.names[count.index]
  tags              = { Name = "${local.name}-sandbox-${count.index}" }
}

resource "aws_security_group" "sandbox" {
  name        = "${local.name}-sandbox-no-egress"
  description = "Table MicroVMs: no inbound, no outbound"
  vpc_id      = aws_vpc.sandbox.id
  # No ingress / egress blocks on purpose.
}

# Lambda assumes this role to create the connector's network interfaces.
resource "aws_iam_role" "network_connector" {
  name               = "${local.name}-network-connector"
  assume_role_policy = data.aws_iam_policy_document.lambda_trust.json
}

resource "aws_iam_role_policy_attachment" "network_connector" {
  role       = aws_iam_role.network_connector.name
  policy_arn = "arn:aws:iam::aws:policy/AWSLambdaNetworkConnectorOperatorPolicy"
}

resource "aws_lambdacore_network_connector" "sandbox" {
  count         = var.egress_connector_arn == "" ? 1 : 0
  name          = "${local.name}-no-internet"
  operator_role = aws_iam_role.network_connector.arn

  configuration {
    vpc_egress_configuration {
      subnet_ids                        = aws_subnet.sandbox[*].id
      security_group_ids                = [aws_security_group.sandbox.id]
      network_protocol                  = "IPv4"
      associated_compute_resource_types = ["MicroVm"]
    }
  }

  depends_on = [aws_iam_role_policy_attachment.network_connector]
}

locals {
  # Your own connector wins (e.g. a VPC with an allow-list proxy); otherwise: no internet.
  table_egress_connector = (var.egress_connector_arn != ""
    ? var.egress_connector_arn
  : aws_lambdacore_network_connector.sandbox[0].arn)
}
