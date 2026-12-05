"""Solo para las pruebas simuladas (05/12/2026): acorta las esperas fijas del robot (wait_for_timeout de Playwright y
las pausas/reintentos con time.sleep). Las páginas simuladas responden al instante; sin esto las pruebas tardaban
~13 minutos y en el servidor cargado se pasaban del tope y la versión quedaba rechazada sin ninguna falla.
NUNCA se importa desde el robot: solo desde robots/pruebas/test_*.py."""
import time

from playwright.sync_api import Frame, Page

TOPE_MS = 150
_pw, _fw, _sl = Page.wait_for_timeout, Frame.wait_for_timeout, time.sleep
Page.wait_for_timeout = lambda self, timeout: _pw(self, min(timeout, TOPE_MS))
Frame.wait_for_timeout = lambda self, timeout: _fw(self, min(timeout, TOPE_MS))
time.sleep = lambda s: _sl(min(s, TOPE_MS / 1000))

