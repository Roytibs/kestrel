# The interpreter itself, through exec: python-appimage's usr/bin/python wrapper would add a
# second shell, and both shells would stay alive as long as Kestrel. Of the wrapper's exports
# only the certificates matter (Tcl/Tk is unused).
export SSL_CERT_FILE="${APPDIR}/opt/_internal/certs.pem"
exec "${APPDIR}/opt/python{{ python-version }}/bin/python{{ python-version }}" -I -m kestrel "$@"
