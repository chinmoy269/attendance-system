const form = document.querySelector('[data-locate]');
if (form) {
  const hint = form.querySelector('.hint');
  const button = form.querySelector('button');
  const timer = document.querySelector('#timer');
  let expired = false;
  let watch = null, timeout, retry, settle, attempt = 0;
  const radius = Number(form.dataset.locate);
  const accuracyLimit = Number(form.dataset.accuracy) || radius;
  const classroom = form.querySelector('[name="classroom"]');
  const review = form.querySelector('#review-point');
  const permissions = [...form.querySelectorAll('[data-choice][required]')];
  const permitted = () => permissions.length > 0 && permissions.every(input => input.checked);
  let controller;
  const manualHint = 'Using the entered classroom coordinates. Students must be within ' + radius + ' m of this point.';
  function stop(message = '') {
    attempt++;
    controller?.abort();
    if (watch !== null) navigator.geolocation.clearWatch(watch);
    watch = null;
    clearTimeout(timeout);
    clearTimeout(settle);
    clearInterval(retry);
    hint.textContent = message;
    button.disabled = expired;
  }
  window.addEventListener('pagehide', () => stop());
  for (const box of permissions) {
    box.addEventListener('change', () => {
      if (box.checked) return;
      stop('Check stopped. Review the permissions before trying again.');
      if (review) {
        review.hidden = true;
        const link = review.querySelector('[data-map]');
        link.removeAttribute('href');
        delete link.dataset.href;
        delete link.dataset.point;
        review.querySelector('[data-choice="maps"]').checked = false;
      }
    });
  }
  if (classroom) {
    const syncLocation = () => {
      review.hidden = true;
      stop(classroom.value.trim() ? manualHint :
        'Allow location access or paste classroom coordinates above to skip device GPS.');
    };
    classroom.addEventListener('input', syncLocation);
    syncLocation();
    const check = review.querySelector('#check-point');
    const confirm = review.querySelector('#confirm-point');
    check.addEventListener('click', event => {
      if (!permitted() || !check.hasAttribute('href')) {
        event.preventDefault();
        return;
      }
      // Freeze the reviewed coordinates so a later GPS callback cannot change the pin.
      stop('Verify the pin before confirming. Students must be within ' + radius + ' m of it.');
      confirm.disabled = false;
    });
    confirm.addEventListener('click', () => {
      if (review.hidden || confirm.disabled) return;
      classroom.value = check.dataset.point;
      syncLocation();
      form.requestSubmit();
    });
  }
  if (timer) {
    const end = Date.now() + 1000 * Number(timer.dataset.seconds);
    function tick() {
      const seconds = Math.ceil((end - Date.now()) / 1000);
      expired = seconds <= 0;
      timer.textContent = expired ? 'Form expired. Scan again.' : seconds + ' seconds left';
      if (expired && watch !== null) stop();
      if (expired) button.disabled = true;
    }
    tick();
    setInterval(tick, 300);
  }
  form.addEventListener('submit', event => {
    if (!permitted()) {
      event.preventDefault();
      form.reportValidity();
      return;
    }
    if (classroom?.value.trim()) {
      stop(manualHint);
      return;
    }
    event.preventDefault();
    if (expired || button.disabled) return;
    if (!window.isSecureContext || !navigator.geolocation) {
      hint.textContent = 'Open this page over HTTPS or on localhost in a browser with location support.';
      return;
    }
    button.disabled = true;
    if (review) review.hidden = true;
    const current = ++attempt;
    controller = new AbortController();
    let best = Infinity, bestCoords, outside, checking = false, pending, lastCheck = 0;
    hint.textContent = 'Checking location… Required accuracy: ' + accuracyLimit + ' m or better.';
    timeout = setTimeout(() => {
      if (outside) {
        stop(outside + ' If you are in class, ask the instructor to check the classroom point and retry.');
        return;
      }
      if (best <= accuracyLimit) {
        if (classroom) submitReading(bestCoords);
        else stop('Could not confirm the distance in time. Check your connection and retry.');
        return;
      }
      stop(Number.isFinite(best)
        ? 'Best accuracy was ' + Math.ceil(best) + ' m. Need ' + accuracyLimit + ' m or better. ' +
          (classroom ? 'Check the detected point below or enter the correct coordinates.' : 'Enable precise location, move near a window or use a GPS phone and retry.')
        : 'No location received. Turn on device location services and Wi-Fi, then retry.');
    }, 25000);
    function submitReading(coords) {
      if (expired || current !== attempt || !permitted()) return;
      stop('Location verified. Submitting…');
      button.disabled = true;
      for (const [name, value] of Object.entries({lat:coords.latitude, lon:coords.longitude, accuracy:coords.accuracy})) {
        const field = form.elements[name] || document.createElement('input');
        Object.assign(field, {type:'hidden', name, value});
        form.append(field);
      }
      form.submit();
    }
    async function checkStudent() {
      if (checking || !pending || current !== attempt || !permitted()) return;
      const delay = lastCheck + 1800 - Date.now();
      if (delay > 0) {
        clearTimeout(settle);
        settle = setTimeout(checkStudent, delay);
        return;
      }
      const coords = pending;
      pending = null;
      checking = true;
      lastCheck = Date.now();
      try {
        const body = new URLSearchParams({
          check_location:'1', nonce:form.elements.nonce.value,
          allow_location:form.elements.allow_location.value,
          allow_attendance:form.elements.allow_attendance.value,
          csrfmiddlewaretoken:form.elements.csrfmiddlewaretoken.value,
          lat:coords.latitude, lon:coords.longitude, accuracy:coords.accuracy
        });
        const signal = AbortSignal.any && AbortSignal.timeout
          ? AbortSignal.any([controller.signal, AbortSignal.timeout(6000)]) : controller.signal;
        const response = await fetch(form.action, {method:'POST', body, signal});
        if (current !== attempt) return;
        if (!response.headers.get('content-type')?.includes('application/json')) {
          stop('Session unavailable or expired. Scan the current QR again.');
          return;
        }
        const result = await response.json();
        if (current !== attempt) return;
        if (!response.ok) return stop(result.error || 'Location check failed. Retry.');
        if (result.inside) return submitReading(coords);
        outside = 'Outside classroom radius: ' + result.metres + ' m from the classroom point. Limit: ' + radius + ' m.';
        hint.textContent = outside + ' Checking again…';
      } catch {
        if (current === attempt) hint.textContent = 'Location check interrupted. Retrying…';
      } finally {
        checking = false;
        if (pending) checkStudent();
      }
    }
    function reading({coords}) {
      if (expired || current !== attempt || !(coords.accuracy > 0)) return;
      if (coords.accuracy < best) {
        best = coords.accuracy;
        bestCoords = coords;
        if (review && best > accuracyLimit) {
          const point = coords.latitude.toFixed(7) + ',' + coords.longitude.toFixed(7);
          const check = review.querySelector('#check-point');
          check.dataset.point = point;
          check.dataset.href = 'https://www.google.com/maps/search/?api=1&query=' + encodeURIComponent(point);
          if (review.querySelector('[data-choice="maps"]').checked) {
            check.href = check.dataset.href;
            check.setAttribute('aria-disabled', 'false');
          }
          review.querySelector('#estimate').textContent = 'Estimated accuracy: ' + Math.ceil(best) +
            ' m. You can check this point now without waiting.';
          review.querySelector('#confirm-point').disabled = true;
          review.hidden = false;
        }
      }
      if (coords.accuracy > accuracyLimit) {
        if (best > accuracyLimit) hint.textContent = 'Best accuracy: ' + Math.ceil(best) + ' m. Waiting for ' + accuracyLimit + ' m or better…';
        return;
      }
      if (classroom) {
        review.hidden = true;
        if (best <= 15) return submitReading(bestCoords);
        hint.textContent = 'Best accuracy: ' + Math.ceil(best) + ' m. Refining the classroom point…';
        if (!settle) settle = setTimeout(() => submitReading(bestCoords), 4000);
      } else {
        pending = coords;
        checkStudent();
      }
    }
    function failure(error) {
      if (current !== attempt) return;
      if (error.code === 1) {
        stop('Location blocked. Allow location for this site in the address bar and enable location access for your browser in device settings. Then retry.');
      } else {
        hint.textContent = 'Waiting for location… Check device location services and Wi-Fi.';
      }
    }
    settle = null;
    const options = {enableHighAccuracy:true, timeout:25000, maximumAge:0};
    watch = navigator.geolocation.watchPosition(reading, failure, options);
    // Some providers only notify a watch after the device moves.
    retry = setInterval(() => navigator.geolocation.getCurrentPosition(reading, failure,
      {...options, timeout:4000}), 5000);
  });
}

if (document.querySelector('[data-live]')) {
  const qr = document.querySelector('#qr');
  const refresh = document.querySelector('#refresh');
  let index = -1, until = 0;
  if (qr) {
    document.querySelector('#expand').onclick = () => document.fullscreenElement ?
      document.exitFullscreen() : document.querySelector('#display').requestFullscreen();
    setInterval(() => {
      if (until && Date.now() >= until) {
        qr.removeAttribute('src');
        index = -1;
        until = 0;
        refresh.textContent = 'Refreshing QR…';
      }
      if (until) refresh.textContent = 'QR refreshes in ' + Math.ceil((until-Date.now())/1000) + 's';
    }, 250);
  }
  async function update() {
    let delay = 2500;
    try {
      const started = Date.now();
      const response = await fetch('status/?index=' + index, {cache:'no-store', signal:AbortSignal.timeout?.(10000)});
      if (response.redirected) return location.reload();
      if (!response.ok) throw new Error('Status unavailable');
      const data = await response.json();
      if (data.closed || Number(data.paused) !== Number(document.querySelector('[data-live]').dataset.paused)) return location.reload();
      document.querySelector('#count').textContent = data.present.length;
      if (data.present.length) document.querySelector('#relocate-classroom')?.remove();
      const ids = new Set(data.present);
      document.querySelectorAll('[data-mark]').forEach(el => {
        el.textContent = ids.has(Number(el.dataset.mark)) ? 'Present' : 'Waiting';
      });
      if (qr) {
        if (!data.qr && !qr.hasAttribute('src')) {
          index = -1;
          setTimeout(update, 100);
          return;
        }
        if (data.qr) {
          qr.src = 'data:image/png;base64,' + data.qr;
          document.querySelector('#local-warning').hidden = !data.local;
        }
        index = data.index;
        until = started + data.seconds*1000;
        delay = Math.min(delay, Math.max(100, until-Date.now()+50));
      }
    } catch {
      until = 0;
      index = -1;
      if (qr) qr.removeAttribute('src');
      if (refresh) refresh.textContent = 'Connection lost. Retrying…';
    }
    setTimeout(update, delay);
  }
  update();
}
