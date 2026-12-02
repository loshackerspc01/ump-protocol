{{- define "ump.labels" -}}
app.kubernetes.io/part-of: ump
app.kubernetes.io/instance: {{ .root.Release.Name | quote }}
app.kubernetes.io/component: {{ .name | quote }}
{{- end -}}

{{- define "ump.podSecurity" -}}
runAsNonRoot: true
runAsUser: {{ .uid }}
runAsGroup: {{ .uid }}
fsGroup: {{ .uid }}
seccompProfile:
  type: RuntimeDefault
{{- end -}}

{{- define "ump.containerSecurity" -}}
allowPrivilegeEscalation: false
readOnlyRootFilesystem: true
capabilities:
  drop: [ALL]
{{- end -}}

{{- define "ump.resources" -}}
requests: {cpu: 40m, memory: 40Mi}
limits: {cpu: "1", memory: 320Mi}
{{- end -}}

{{- define "ump.mounts" -}}
- {name: temp, mountPath: /tmp}
{{- range $path, $identity := . }}
- name: {{ $identity }}
  mountPath: {{ $path }}
  readOnly: true
{{- end }}
{{- end -}}

{{- define "ump.volumes" -}}
- name: temp
  emptyDir: {sizeLimit: 128Mi}
{{- range $identity := values .mounts | uniq | sortAlpha }}
- name: {{ $identity }}
  secret:
    secretName: {{ printf "%s%s" $.root.Values.identityPrefix $identity }}
    defaultMode: 288
{{- end }}
{{- end -}}

{{- define "ump.env" -}}
{{- range $key, $value := . }}
- name: {{ $key }}
  value: {{ $value | quote }}
{{- end }}
{{- end -}}

{{- define "ump.http" -}}
{{- list "python" "-m" "uvicorn" . "--host" "0.0.0.0" "--port" "8080" "--no-proxy-headers" "--no-access-log" "--limit-concurrency" "32" | toJson -}}
{{- end -}}

{{- define "ump.profileEnv" -}}
UMP_COGNITIVE: {{ if .Values.components.cognitive }}"1"{{ else }}"0"{{ end }}
UMP_STUDIO: {{ if .Values.components.studio }}"1"{{ else }}"0"{{ end }}
UMP_NATS_REPLICAS: {{ .Values.data.natsReplicas | quote }}
{{- end -}}

{{- define "ump.httpProbe" -}}
httpGet: {path: {{ . }}, port: 8080}
timeoutSeconds: 4
periodSeconds: 4
{{- end -}}
