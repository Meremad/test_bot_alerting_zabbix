import sys
from . import config,engine,db
if not config.MOCK: raise SystemExit('Mock mode required')
db.init(); engine.simulate(sys.argv[1] if len(sys.argv)>1 else 'random'); print('Mock event recorded; dispatcher will process it on next poll.')
