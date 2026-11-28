import importlib.util,json,pathlib,sys,tempfile
root=pathlib.Path(sys.argv[1]);spec=importlib.util.spec_from_file_location('metrics',root/'scripts/summarize_results.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
assert m.H(.5)==1 and m.H(0)==m.H(1)==0
sparse=m.conditional([0,1]*4,4)
assert sparse['coverage']==0 and sparse['estimate'] is None and not sparse['supported']
b=m.block([0,1]*32,2)
assert b['nonoverlapping_words']==32 and b['estimate_per_bit']==0
issues=[];x=m.finite_json({'overflow':float('nan'),'entropy':0.,'nested':[float('inf')]},issues=issues)
assert x['overflow'] is None and x['nested'][0] is None and x['entropy']==0
assert len(issues)==2;json.dumps(x,allow_nan=False)
print('Reporting: sparse context support, nonoverlapping blocks, overflow accounting passed')
