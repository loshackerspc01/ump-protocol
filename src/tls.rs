//! Transport security for the UMP core: TLS 1.3 only (RFC 8446, NIST SP 800-52 Rev. 2) with
//! mutual authentication. A caller must present a certificate issued by the suite's private CA;
//! its common name becomes the caller's identity, so a service cannot publish events as another.
//!
//! Without `TLS_CERT_FILE` the runtime speaks plain HTTP, which is how the tests and the demo run.
use rustls::pki_types::{pem::PemObject, CertificateDer, PrivateKeyDer};
use std::io;
use std::sync::Arc;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum ClientAuth {
    Off,
    Optional,
    Required,
}

#[derive(Clone, Debug)]
pub struct Files {
    pub cert: String,
    pub key: String,
    pub ca: String,
    pub client_auth: ClientAuth,
}

impl Files {
    /// `TLS_CERT_FILE`, `TLS_KEY_FILE`, `TLS_CA_FILE` and `TLS_CLIENT_AUTH` (off|optional|required;
    /// the core defaults to required).
    pub fn from_env() -> Option<Self> {
        let var = |name: &str| std::env::var(name).ok().filter(|v| !v.trim().is_empty());
        Some(Self {
            cert: var("TLS_CERT_FILE")?,
            key: var("TLS_KEY_FILE").unwrap_or_else(|| "/run/tls/tls.key".into()),
            ca: var("TLS_CA_FILE").unwrap_or_else(|| "/run/tls/ca.crt".into()),
            client_auth: match var("TLS_CLIENT_AUTH").as_deref() {
                Some("off") => ClientAuth::Off,
                Some("optional") => ClientAuth::Optional,
                _ => ClientAuth::Required,
            },
        })
    }
}

fn invalid(error: impl std::fmt::Display) -> io::Error {
    io::Error::new(io::ErrorKind::InvalidData, format!("TLS: {error}"))
}

fn provider() -> Arc<rustls::crypto::CryptoProvider> {
    Arc::new(rustls::crypto::aws_lc_rs::default_provider())
}

fn roots(ca: &str) -> io::Result<rustls::RootCertStore> {
    let mut roots = rustls::RootCertStore::empty();
    for cert in CertificateDer::pem_file_iter(ca).map_err(invalid)? {
        roots.add(cert.map_err(invalid)?).map_err(invalid)?;
    }
    Ok(roots)
}

/// TLS 1.3 server configuration, requiring client certificates unless told otherwise.
pub fn server_config(files: &Files) -> io::Result<Arc<rustls::ServerConfig>> {
    let certs = CertificateDer::pem_file_iter(&files.cert)
        .map_err(invalid)?
        .collect::<Result<Vec<_>, _>>()
        .map_err(invalid)?;
    let key = PrivateKeyDer::from_pem_file(&files.key).map_err(invalid)?;
    let builder = rustls::ServerConfig::builder_with_provider(provider())
        .with_protocol_versions(&[&rustls::version::TLS13])
        .map_err(invalid)?;
    let builder = match files.client_auth {
        ClientAuth::Off => builder.with_no_client_auth(),
        mode => {
            let verifier = rustls::server::WebPkiClientVerifier::builder_with_provider(
                Arc::new(roots(&files.ca)?),
                provider(),
            );
            let verifier = if mode == ClientAuth::Optional {
                verifier.allow_unauthenticated()
            } else {
                verifier
            };
            builder.with_client_cert_verifier(verifier.build().map_err(invalid)?)
        }
    };
    let mut config = builder.with_single_cert(certs, key).map_err(invalid)?;
    config.alpn_protocols = vec![b"http/1.1".to_vec()];
    Ok(Arc::new(config))
}

/// Trusts the suite's CA and presents this runtime's certificate, which the delegates' TLS
/// listeners verify. Fails rather than falling back to plain text when the files are unreadable.
pub fn client(
    builder: reqwest::blocking::ClientBuilder,
    files: &Files,
) -> io::Result<reqwest::blocking::ClientBuilder> {
    let ca = std::fs::read(&files.ca)?;
    let mut pem = std::fs::read(&files.cert)?;
    pem.push(b'\n');
    pem.extend_from_slice(&std::fs::read(&files.key)?);
    Ok(builder
        .tls_certs_merge([reqwest::Certificate::from_pem(&ca).map_err(invalid)?])
        .identity(reqwest::Identity::from_pem(&pem).map_err(invalid)?))
}

/// The subject common name of a DER certificate. The issuer's name comes first in the
/// certificate and the extensions the suite issues carry no names, so the subject's is the last.
pub fn common_name(der: &[u8]) -> Option<String> {
    const CN_OID: [u8; 5] = [0x06, 0x03, 0x55, 0x04, 0x03];
    let at = der.windows(CN_OID.len()).rposition(|w| w == CN_OID)? + CN_OID.len();
    let (&tag, rest) = der.get(at..)?.split_first()?;
    // UTF8String, PrintableString or IA5String, short-form length.
    if !matches!(tag, 0x0c | 0x13 | 0x16) {
        return None;
    }
    let (&len, rest) = rest.split_first()?;
    if len >= 0x80 {
        return None;
    }
    let name = std::str::from_utf8(rest.get(..usize::from(len))?).ok()?;
    (!name.is_empty()
        && name
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b == b'-' || b == b'_'))
    .then(|| name.to_owned())
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A throwaway certificate (CN=security-agent, issued by CN=Test CA), not part of any PKI.
    const CERT: &str = include_str!("../tests/fixtures/client.pem");

    #[test]
    fn the_subject_name_identifies_the_caller() {
        let der = CertificateDer::from_pem_slice(CERT.as_bytes()).unwrap();
        assert_eq!(common_name(&der).as_deref(), Some("security-agent"));
    }

    #[test]
    fn malformed_names_are_ignored() {
        assert_eq!(common_name(&[]), None);
        assert_eq!(
            common_name(&[0x06, 0x03, 0x55, 0x04, 0x03, 0x0c, 0x03, b'a', b' ', b'b']),
            None
        );
        assert_eq!(
            common_name(&[0x06, 0x03, 0x55, 0x04, 0x03, 0x02, 0x01, 0x01]),
            None
        );
        assert_eq!(
            common_name(&[0x06, 0x03, 0x55, 0x04, 0x03, 0x0c, 0x05, b'a']),
            None
        );
    }
}
