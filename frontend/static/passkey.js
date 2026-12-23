(() => {
  const form = document.querySelector('#passkey-form');
  if (!form) return;
  const status = document.querySelector('#passkey-status');
  const button = form.querySelector('button');
  const from64 = value => Uint8Array.from(atob(value.replace(/-/g, '+').replace(/_/g, '/')), c => c.charCodeAt(0));
  const to64 = value => {
    if (!value) return null;
    const bytes = new Uint8Array(value);
    let binary = '';
    for (const byte of bytes) binary += String.fromCharCode(byte);
    return btoa(binary).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
  };
  async function post(url, data) {
    const response = await fetch(url, {method:'POST', credentials:'same-origin',
      headers:{'Content-Type':'application/json', 'X-CSRFToken':form.elements.csrfmiddlewaretoken.value},
      body:JSON.stringify(data)});
    if (!response.headers.get('content-type')?.includes('application/json')) throw Error('Request failed. Reload the page and try again.');
    const result = await response.json();
    if (!response.ok) throw Error(result.error || 'Request failed.');
    return result;
  }
  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (!window.PublicKeyCredential || !window.isSecureContext) {
      status.textContent = 'Passkeys require a supported browser and a trusted HTTPS address.';
      return;
    }
    button.disabled = true;
    try {
      const register = form.dataset.mode === 'enroll';
      const data = register ? {code:form.elements.code.value.trim(), terms:form.elements.terms.checked,
        termsVersion:form.elements.terms.dataset.version} : {uid:form.elements.uid.value.trim()};
      status.textContent = 'Waiting for your device…';
      const options = await post(form.dataset.options, data);
      options.challenge = from64(options.challenge);
      if (options.user) options.user.id = from64(options.user.id);
      for (const item of [...(options.allowCredentials || []), ...(options.excludeCredentials || [])]) item.id = from64(item.id);
      const credential = register ? await navigator.credentials.create({publicKey:options}) :
        await navigator.credentials.get({publicKey:options});
      if (!credential) throw Error('Passkey request cancelled.');
      const r = credential.response;
      const response = {clientDataJSON:to64(r.clientDataJSON)};
      if (register) {
        response.attestationObject = to64(r.attestationObject);
        if (r.getTransports) response.transports = r.getTransports();
      } else {
        response.authenticatorData = to64(r.authenticatorData);
        response.signature = to64(r.signature);
        response.userHandle = to64(r.userHandle);
      }
      const result = await post(form.dataset.finish, {...data, credential:{id:credential.id,
        rawId:to64(credential.rawId), type:credential.type, response,
        clientExtensionResults:credential.getClientExtensionResults()}});
      if (register) {
        form.reset();
        status.textContent = 'Passkey registered. Scan the classroom QR to give attendance.';
      } else {
        location.assign(result.next);
      }
    } catch (error) {
      status.textContent = error.name === 'NotAllowedError' ? 'Passkey request cancelled or timed out. Try again.' : error.message;
    } finally {
      button.disabled = false;
    }
  });
})();
