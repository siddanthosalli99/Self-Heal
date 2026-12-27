# One EC2 instance running k3s. Create with `make cloud-up`, remove with `make cloud-down`.
terraform {
  required_version = ">= 1.15"
  required_providers {
    aws = { source = "hashicorp/aws", version = "6.75.0" }
  }
  # The bucket name contains the AWS account ID, so the Makefile passes it at init (public repo).
  backend "s3" {
    key          = "cluster.tfstate"
    region       = "ap-south-1"
    use_lockfile = true # native S3 locking, no DynamoDB table
  }
}

provider "aws" {
  region = "ap-south-1"
  default_tags { tags = { Project = "self-heal" } }
}

variable "instance_type" {
  description = "Must be free-tier eligible for this account. The full platform needs about 4 GB of RAM."
  type        = string
  default     = "m7i-flex.large" # 2 vCPU, 8 GB
}

# ---- Network: one public subnet. No NAT gateway or load balancer (both are billed hourly). ----
resource "aws_vpc" "main" {
  cidr_block           = "10.20.0.0/16"
  enable_dns_hostnames = true # CloudFront finds the node by its public DNS name
  tags                 = { Name = "self-heal" }
}

resource "aws_internet_gateway" "main" {
  vpc_id = aws_vpc.main.id
}

# Not every availability zone offers every instance type.
data "aws_ec2_instance_type_offerings" "zones" {
  location_type = "availability-zone"
  filter {
    name   = "instance-type"
    values = [var.instance_type]
  }
}

resource "aws_subnet" "public" {
  vpc_id            = aws_vpc.main.id
  cidr_block        = "10.20.1.0/24"
  availability_zone = sort(data.aws_ec2_instance_type_offerings.zones.locations)[0]
}

resource "aws_route_table" "public" {
  vpc_id = aws_vpc.main.id
  route {
    cidr_block = "0.0.0.0/0"
    gateway_id = aws_internet_gateway.main.id
  }
}

resource "aws_route_table_association" "public" {
  subnet_id      = aws_subnet.public.id
  route_table_id = aws_route_table.public.id
}

# No ingress rules here: we get in through SSM, where the instance calls out to AWS. public.tf may add one.
resource "aws_security_group" "node" {
  name        = "self-heal-node"
  description = "No inbound, all outbound"
  vpc_id      = aws_vpc.main.id
}

resource "aws_vpc_security_group_egress_rule" "all" {
  security_group_id = aws_security_group.node.id
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "-1"
}

# ---- IAM: the instance may talk to SSM and nothing else. ----
resource "aws_iam_role" "node" {
  name = "self-heal-node"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "sts:AssumeRole"
      Principal = { Service = "ec2.amazonaws.com" }
    }]
  })
}

resource "aws_iam_role_policy_attachment" "ssm" {
  role       = aws_iam_role.node.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

resource "aws_iam_instance_profile" "node" {
  name = "self-heal-node"
  role = aws_iam_role.node.name
}

# ---- The node ----
data "aws_ec2_instance_type" "node" {
  instance_type = var.instance_type
}

# Canonical publishes the newest Ubuntu 24.04 image ID here. The SSM agent is preinstalled.
data "aws_ssm_parameter" "ubuntu" {
  name = "/aws/service/canonical/ubuntu/server/24.04/stable/current/amd64/hvm/ebs-gp3/ami-id"
}

resource "aws_instance" "node" {
  ami                         = data.aws_ssm_parameter.ubuntu.insecure_value
  instance_type               = var.instance_type
  subnet_id                   = aws_subnet.public.id
  vpc_security_group_ids      = [aws_security_group.node.id]
  iam_instance_profile        = aws_iam_instance_profile.node.name
  associate_public_ip_address = true # for outbound traffic; not an Elastic IP, so it goes away with the instance

  # The public demo is stopped every night instead, see public.tf
  user_data                   = var.public ? replace(file("${path.module}/user-data.sh"), "shutdown -h +480", ": not for the public demo") : file("${path.module}/user-data.sh")
  user_data_replace_on_change = true

  # user-data.sh powers the machine off after 8 hours. "terminate" makes that delete it (and its disk).
  instance_initiated_shutdown_behavior = var.public ? "stop" : "terminate"

  root_block_device {
    volume_type           = "gp3"
    volume_size           = 30
    encrypted             = true
    delete_on_termination = true
  }

  # IMDSv2 only, and one network hop: pods can't read the instance's IAM credentials.
  metadata_options {
    http_tokens                 = "required"
    http_put_response_hop_limit = 1
  }

  tags        = { Name = "self-heal" }
  volume_tags = { Name = "self-heal", Project = "self-heal" }

  lifecycle {
    # A new Ubuntu image shouldn't replace a running node. Nor should a stopped one, which has no address of its own.
    ignore_changes = [ami, associate_public_ip_address]
    precondition {
      condition     = data.aws_ec2_instance_type.node.free_tier_eligible
      error_message = "${var.instance_type} is not free-tier eligible for this account."
    }
  }

  depends_on = [aws_route_table_association.public] # user-data needs internet access
}

output "instance_id" {
  value = aws_instance.node.id
}
