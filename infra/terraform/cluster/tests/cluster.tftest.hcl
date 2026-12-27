# Offline checks of the cost and security guards: AWS is mocked, so no account or credentials are needed.
mock_provider "aws" {
  mock_data "aws_ec2_instance_type" {
    defaults = { free_tier_eligible = true }
  }
  mock_data "aws_ec2_instance_type_offerings" {
    defaults = { locations = ["ap-south-1b", "ap-south-1a"] }
  }
  mock_resource "aws_iam_role" {
    defaults = { arn = "arn:aws:iam::123456789012:role/mock" }
  }
  mock_resource "aws_cloudfront_function" {
    defaults = { arn = "arn:aws:cloudfront::123456789012:function/mock" }
  }
}

run "guards" {
  command = plan
  assert {
    condition     = aws_instance.node.instance_initiated_shutdown_behavior == "terminate" && strcontains(aws_instance.node.user_data, "shutdown -h +480")
    error_message = "A forgotten instance must delete itself."
  }
  assert {
    condition     = aws_instance.node.root_block_device[0].delete_on_termination
    error_message = "The disk must not outlive the instance."
  }
  assert {
    condition     = aws_instance.node.metadata_options[0].http_tokens == "required"
    error_message = "IMDSv2 must be required."
  }
}

run "refuses_paid_instance_types" {
  command = plan
  override_data {
    target = data.aws_ec2_instance_type.node
    values = { free_tier_eligible = false }
  }
  expect_failures = [aws_instance.node]
}

run "private_unless_asked" {
  command = plan
  assert {
    condition     = length(aws_vpc_security_group_ingress_rule.cloudfront) + length(aws_eip.page) + length(aws_cloudfront_distribution.page) == 0
    error_message = "Without public=true nothing may be reachable from outside."
  }
}

run "public_demo" {
  command = apply # mocked, creates nothing
  variables { public = true }
  assert {
    condition     = aws_instance.node.instance_initiated_shutdown_behavior == "stop" && !strcontains(aws_instance.node.user_data, "shutdown -h")
    error_message = "The public node must survive the night."
  }
  assert {
    condition     = aws_vpc_security_group_ingress_rule.cloudfront[0].cidr_ipv4 == null && aws_vpc_security_group_ingress_rule.cloudfront[0].from_port == 30080 && aws_vpc_security_group_ingress_rule.cloudfront[0].to_port == 30080
    error_message = "Only CloudFront may come in, and only to the public page."
  }
  assert {
    condition     = aws_scheduler_schedule.hours["start"].end_date != null && aws_scheduler_schedule.hours["stop"].end_date == null
    error_message = "Starting must end before the Free plan does, stopping must not."
  }
}
