# Offline checks of the cost and security guards: AWS is mocked, so no account or credentials are needed.
mock_provider "aws" {
  mock_data "aws_ec2_instance_type" {
    defaults = { free_tier_eligible = true }
  }
  mock_data "aws_ec2_instance_type_offerings" {
    defaults = { locations = ["ap-south-1b", "ap-south-1a"] }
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
