// Copy this file alongside main.bicep (for example, to replay.bicepparam),
// then edit the values in your copy and pass it to deploy.sh or deploy.ps1.
using './main.bicep'

// Required. Prefix for the Azure resource names. Use 2-22 lowercase letters,
// digits, and nonconsecutive hyphens; start with a letter and end with a letter or digit.
param namePrefix = 'offline-replay'
