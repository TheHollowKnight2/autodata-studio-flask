"""Entry point for the Modular Monolith edition of AutoData Studio."""

from autodata import create_app
from autodata.shared import AppConfig

config = AppConfig()
app = create_app(config=config)

if __name__ == "__main__":
    app.run(host=config.host, port=config.port, debug=config.debug)
