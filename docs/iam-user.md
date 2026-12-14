# Create an IAM user for Terraform

Terraform signs in to AWS with an access key. The key belongs to an IAM user of its own, never to the root user: a key that leaks can then be deleted, and the account stays yours.

Sign in to <https://console.aws.amazon.com> as the root user (or as an administrator).

## 1. Create the user

Open **IAM → Users → Create user** (type `IAM` in the search bar at the top).

![Users in the IAM console, with Create user](images/iam-user/01-users.png)

Enter the **User name**, such as `terraform`. Leave **Provide user access to the AWS Management Console** off: this user works from the command line only. Choose **Next**.

![The user name, with console access off](images/iam-user/02-details.png)

## 2. Give it permissions

Choose **Attach policies directly**, search for `AdministratorAccess`, tick it and choose **Next**, then **Create user**.

![AdministratorAccess ticked under Attach policies directly](images/iam-user/03-permissions.png)

`AdministratorAccess` is the simple way for an account that holds only your own projects: the module makes S3 buckets, a DynamoDB table, Lambda functions and their IAM role, API Gateway, Cognito, CloudFront, ACM certificates, Route 53 records, SSM parameters, EventBridge Scheduler schedules and an SES identity. For a narrower policy, see the list in [What you need](../README.md#what-you-need).

## 3. Create an access key

Open the new user → **Security credentials** → **Access keys** → **Create access key**.

![Create access key in the Security credentials of the user](images/iam-user/04-security-credentials.png)

Choose **Command Line Interface (CLI)**.

![The use case Command Line Interface (CLI)](images/iam-user/05-use-case.png)

Below the use cases, AWS recommends alternatives: `aws login`, which signs the CLI in with your console sign-in, and CloudShell. They suit a person at the console; an access key of a user of its own is the simplest for Terraform on one workstation. Tick **I understand the above recommendation and want to proceed to create an access key** and choose **Next**.

![Alternatives recommended, and the confirmation ticked](images/iam-user/06-confirmation.png)

Optionally add a description tag, such as `MacBook`, and choose **Create access key**.

The **Secret access key** is shown only now: choose **Download .csv file**, or copy both keys into a password manager. If it is lost, delete the key and create another one.

## 4. Configure the AWS CLI

Save the key as a named profile, such as `contacts`:

```bash
aws configure --profile contacts
```

```text
AWS Access Key ID [None]: AKIA…
AWS Secret Access Key [None]: …
Default region name [None]: eu-central-1
Default output format [None]: json
```

The key is kept in `~/.aws/credentials` on your computer, never in the repository. Check it:

```bash
aws sts get-caller-identity --profile contacts
```

It prints the account id and the ARN of the user:

```json
{
    "UserId": "AIDAEXAMPLEUSERID1234",
    "Account": "123456789012",
    "Arn": "arn:aws:iam::123456789012:user/terraform"
}
```

Terraform and the AWS CLI use the profile when it is in the environment of the shell:

```bash
export AWS_PROFILE=contacts            # macOS, Linux
$env:AWS_PROFILE = "contacts"          # Windows PowerShell
```

## 5. Create the bucket of the Terraform state

Terraform keeps what it made in a state file, in an S3 bucket of its own. Bucket names are global across AWS, so add something of your own, such as the account id:

```bash
aws s3api create-bucket \
  --bucket terraform-state-<account id> \
  --region eu-central-1 \
  --create-bucket-configuration LocationConstraint=eu-central-1
aws s3api put-bucket-versioning \
  --bucket terraform-state-<account id> \
  --versioning-configuration Status=Enabled
```

Versioning keeps the earlier versions of the state, so a broken one can be put back. S3 encrypts the bucket and blocks public access by default.

`terraform init` then takes the bucket as `-backend-config="bucket=terraform-state-<account id>"`: see [From a workstation](../README.md#from-a-workstation).

## Keep the key safe

- Never commit the key, and never put it into a `.tf` or `.tfvars` file.
- If it leaks, or a computer is lost: **IAM → Users → terraform → Security credentials**, **Actions → Deactivate**, then **Delete**, and create a new one.
- Rotate it now and then the same way: create the new key, run `aws configure --profile contacts` again, delete the old one.

Next: deploy the module ([Use the module](../README.md#use-the-module)), then [Connect Google Contacts](google.md) and [Connect iCloud Contacts](icloud.md).
