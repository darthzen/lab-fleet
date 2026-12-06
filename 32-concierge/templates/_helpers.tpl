{{/*
What one bot's skills need, as a sorted, de-duplicated list in JSON.
Fails the render on a skill name that is not in the library.
Call: include "concierge.botNeeds" (dict "root" $ "name" $name "bot" $bot)
*/}}
{{- define "concierge.botNeeds" -}}
{{- $needs := list -}}
{{- range .bot.skills -}}
{{- $s := index $.root.Values.skills . -}}
{{- if not $s -}}
{{- fail (printf "bot %s: skill %q is not in the skills library (values.yaml)" $.name .) -}}
{{- end -}}
{{- $needs = concat $needs ($s.needs | default list) -}}
{{- end -}}
{{- $needs | uniq | sortAlpha | toJson -}}
{{- end -}}

{{/*
What all enabled bots together need, as a JSON list. Decides whether the
shared servers (workspace-mcp, pipeline-mcp) are rendered.
*/}}
{{- define "concierge.allNeeds" -}}
{{- $all := list -}}
{{- range $name, $bot := .Values.bots -}}
{{- if $bot.enabled -}}
{{- $all = concat $all (include "concierge.botNeeds" (dict "root" $ "name" $name "bot" $bot) | fromJsonArray) -}}
{{- end -}}
{{- end -}}
{{- $all | uniq | sortAlpha | toJson -}}
{{- end -}}
