# ── RDS PostgreSQL (ADR-0032, docs/superpowers/specs/2026-12-12-rds-migration-design.md) ──
# Replaces Aurora: a flat-priced db.t4g.small with no per-I/O bill and no cold start.
# The Lambdas run outside the VPC (no NAT, no endpoints), so the instance is publicly
# accessible and they reach it over TLS with IAM tokens. var.db_backend picks the database.

locals {
  # Where PgClient connects when DB_BACKEND=postgres; merged into every DB Lambda's env.
  # The migration Lambda takes the endpoint only: it connects as var.migration_db_user.
  db_endpoint_env = {
    DB_BACKEND = var.db_backend
    DB_HOST    = aws_db_instance.postgres.address
    DB_PORT    = "5432"
    DB_NAME    = var.aurora_database_name
  }
  db_env = merge(local.db_endpoint_env, { DB_USER = var.app_db_user })
}

resource "aws_internet_gateway" "main" {
  vpc_id = aws_vpc.main.id
}

resource "aws_subnet" "public_a" {
  vpc_id                  = aws_vpc.main.id
  cidr_block              = var.public_subnet_a_cidr
  availability_zone       = aws_subnet.db_a.availability_zone
  map_public_ip_on_launch = false
}

resource "aws_subnet" "public_b" {
  vpc_id                  = aws_vpc.main.id
  cidr_block              = var.public_subnet_b_cidr
  availability_zone       = aws_subnet.db_b.availability_zone
  map_public_ip_on_launch = false
}

# The private subnets keep the VPC's main (local-only) route table.
resource "aws_route_table" "public" {
  vpc_id = aws_vpc.main.id

  route {
    cidr_block = "0.0.0.0/0"
    gateway_id = aws_internet_gateway.main.id
  }
}

resource "aws_route_table_association" "public_a" {
  subnet_id      = aws_subnet.public_a.id
  route_table_id = aws_route_table.public.id
}

resource "aws_route_table_association" "public_b" {
  subnet_id      = aws_subnet.public_b.id
  route_table_id = aws_route_table.public.id
}

resource "aws_db_subnet_group" "postgres" {
  name       = "${local.name_prefix}-postgres-subnets"
  subnet_ids = [aws_subnet.public_a.id, aws_subnet.public_b.id]
}

# Open to the internet on 5432 on purpose: the Lambdas run outside the VPC with no fixed
# addresses, so there is no source range to pin. TLS is required (rds.force_ssl, on by default
# in PG16) and logins are IAM tokens or the managed, rotated master password.
resource "aws_security_group" "postgres" {
  name        = "${local.name_prefix}-postgres-sg"
  description = "RDS PostgreSQL: 5432 from anywhere, TLS and IAM auth guard it"
  vpc_id      = aws_vpc.main.id

  ingress {
    from_port   = 5432
    to_port     = 5432
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }

  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }
}

resource "aws_db_instance" "postgres" {
  identifier     = "${local.name_prefix}-postgres"
  engine         = "postgres"
  engine_version = "16.13"
  instance_class = "db.t4g.small"

  allocated_storage     = 20
  max_allocated_storage = 100
  storage_type          = "gp3"
  storage_encrypted     = true

  db_name                             = var.aurora_database_name
  username                            = var.aurora_master_username
  manage_master_user_password         = true
  iam_database_authentication_enabled = true

  # The default parameter group: PG16 already forces SSL.
  db_subnet_group_name   = aws_db_subnet_group.postgres.name
  vpc_security_group_ids = [aws_security_group.postgres.id]
  publicly_accessible    = true
  multi_az               = false

  # Production data, like Aurora: no accidental delete, a final snapshot, a week of backups.
  deletion_protection       = true
  skip_final_snapshot       = false
  final_snapshot_identifier = "${local.name_prefix}-postgres-final"
  backup_retention_period   = 7
  copy_tags_to_snapshot     = true

  auto_minor_version_upgrade   = true
  apply_immediately            = true
  performance_insights_enabled = false

  # RDS rejects a publicly accessible instance in a VPC with no internet gateway.
  depends_on = [aws_route_table_association.public_a, aws_route_table_association.public_b]

  # AWS applies minor upgrades itself; a pinned version would plan a downgrade (see rds.tf).
  lifecycle {
    ignore_changes = [engine_version]
  }
}
