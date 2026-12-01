{{- define "clockwork.name" -}}
{{- .Release.Name | trunc 50 | trimSuffix "-" -}}
{{- end -}}

{{- define "clockwork.postgresName" -}}
{{- printf "%s-postgres" (include "clockwork.name" .) -}}
{{- end -}}

{{- define "clockwork.labels" -}}
app.kubernetes.io/part-of: clockwork
app.kubernetes.io/managed-by: {{ .Release.Service }}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version }}
{{- end -}}

{{- define "clockwork.selectorLabels" -}}
app.kubernetes.io/name: clockwork
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end -}}

{{- define "clockwork.postgresSelectorLabels" -}}
app.kubernetes.io/name: clockwork-postgres
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end -}}
