# Judges and admins sign in with Cognito. Accounts are created by an admin
# (no public sign-up); people receive a temporary password by email.
resource "aws_cognito_user_pool" "main" {
  name                     = local.name
  username_attributes      = ["email"]
  auto_verified_attributes = ["email"]

  admin_create_user_config {
    allow_admin_create_user_only = true
  }

  password_policy {
    minimum_length                   = 12
    require_lowercase                = true
    require_uppercase                = true
    require_numbers                  = true
    require_symbols                  = false
    temporary_password_validity_days = 7
  }

  account_recovery_setting {
    recovery_mechanism {
      name     = "verified_email"
      priority = 1
    }
  }
}

resource "aws_cognito_user_pool_client" "web" {
  name         = "${local.name}-web"
  user_pool_id = aws_cognito_user_pool.main.id

  generate_secret               = false
  prevent_user_existence_errors = "ENABLED"
  explicit_auth_flows           = ["ALLOW_USER_PASSWORD_AUTH", "ALLOW_REFRESH_TOKEN_AUTH"]

  id_token_validity      = 1
  access_token_validity  = 1
  refresh_token_validity = 7
  token_validity_units {
    id_token      = "hours"
    access_token  = "hours"
    refresh_token = "days"
  }
}

resource "aws_cognito_user_group" "admin" {
  name         = "admin"
  user_pool_id = aws_cognito_user_pool.main.id
  description  = "Sees all submissions, contact details and the leaderboard."
}

resource "aws_cognito_user_group" "judge" {
  name         = "judge"
  user_pool_id = aws_cognito_user_pool.main.id
  description  = "Scores films blind (no team names or contact details)."
}

resource "aws_cognito_user" "admins" {
  for_each                 = toset(var.admin_emails)
  user_pool_id             = aws_cognito_user_pool.main.id
  username                 = each.value
  desired_delivery_mediums = ["EMAIL"]
  attributes = {
    email          = each.value
    email_verified = "true"
  }
}

resource "aws_cognito_user" "judges" {
  for_each                 = toset(var.judge_emails)
  user_pool_id             = aws_cognito_user_pool.main.id
  username                 = each.value
  desired_delivery_mediums = ["EMAIL"]
  attributes = {
    email          = each.value
    email_verified = "true"
  }
}

resource "aws_cognito_user_in_group" "admins" {
  for_each     = aws_cognito_user.admins
  user_pool_id = aws_cognito_user_pool.main.id
  group_name   = aws_cognito_user_group.admin.name
  username     = each.value.username
}

resource "aws_cognito_user_in_group" "judges" {
  for_each     = aws_cognito_user.judges
  user_pool_id = aws_cognito_user_pool.main.id
  group_name   = aws_cognito_user_group.judge.name
  username     = each.value.username
}
