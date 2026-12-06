# requires an archive-capable RPC_URL; sends transactions only to a local anvil fork on chain 31337.
"""Measurement harness: mainnet reads; transactions only to chain 31337 on localhost."""
import json, time, subprocess, os
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1] / "results" / "pool-count" / "execution-check"
UP=os.environ.get('RPC_URL','https://ethereum-rpc.publicnode.com'); LOCAL='http://127.0.0.1:18545'
BLOCK='0x1957b63'; HASH='0x09459499270e017b48a84cab915a46b1f6420703ca3aa1ef6c5a5a70370105b4'
WETH='0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2'
HOLDER='0xb4e16d0168e52d35cacd2c6185b44281ec28c9dc'
raw=[]
def rpc(url,method,params):
    if url!=LOCAL: assert method in ('eth_call','eth_getBlockByNumber')
    payload={'jsonrpc':'2.0','id':1,'method':method,'params':params}
    response=json.loads(subprocess.check_output(['curl','-sS','--max-time','120',url,'-H','Content-Type: application/json','--data',json.dumps(payload)]))
    raw.append({'endpoint':'local fork' if url==LOCAL else 'upstream archive','request':payload,'response':response})
    if 'error' in response: raise RuntimeError(response['error'])
    return response['result']
def word(x):return f'{x:064x}' if isinstance(x,int) else x.removeprefix('0x').zfill(64)
def call(token,data,url=LOCAL):return rpc(url,'eth_call',[{'to':token,'data':data},'latest' if url==LOCAL else {'blockHash':HASH,'requireCanonical':True}])
def balance(token,who):return int(call(token,'0x70a08231'+word(who)),16)
def string(value):
    b=bytes.fromhex(value[2:])
    if len(b)==32:return b.rstrip(b'\0').decode(errors='replace')
    offset=int.from_bytes(b[:32]); size=int.from_bytes(b[offset:offset+32]); return b[offset+32:offset+32+size].decode(errors='replace')
def tx(to,data):
    assert int(rpc(LOCAL,'eth_chainId',[]),16)==31337
    h=rpc(LOCAL,'eth_sendTransaction',[{'from':HOLDER,'to':to,'data':data,'gas':hex(3000000)}])
    for _ in range(100):
        receipt=rpc(LOCAL,'eth_getTransactionReceipt',[h])
        if receipt:break
        time.sleep(.1)
    if int(receipt['status'],16)==0:
        try:receipt['trace']=rpc(LOCAL,'debug_traceTransaction',[h,{'tracer':'callTracer'}])
        except Exception as e:receipt['trace_error']=str(e)
    return receipt
out={'block':26573667,'block_hash':HASH,'holder':HOLDER,'metadata':[],'routes':[]}
try:
    for token in ['0x86fadb80d8d2cff3c3680819e4da99c10232ba0f','0x4d13d624a87baa278733c068a174412afa9ca6c8']:
        row={'address':token}
        for name,selector in [('name','06fdde03'),('symbol','95d89b41'),('decimals','313ce567'),('totalSupply','18160ddd')]:
            try:
                value=call(token,'0x'+selector,UP); row[name]=string(value) if name in ('name','symbol') else int(value,16)
            except Exception as e:row[name]={'error':str(e)}
        out['metadata'].append(row)
    assert rpc(LOCAL,'eth_getBlockByNumber',[BLOCK,False])['hash']==HASH
    assert int(rpc(LOCAL,'eth_chainId',[]),16)==31337
    initial=rpc(LOCAL,'evm_snapshot',[])
    for count in (1752,300):
        if count==300:
            assert rpc(LOCAL,'evm_revert',[initial])
        rpc(LOCAL,'anvil_impersonateAccount',[HOLDER]); rpc(LOCAL,'anvil_setBalance',[HOLDER,hex(10**20)])
        route=json.loads((ROOT.parent/str(count)/'scan.json').read_text())['highest_verified_profit_route']
        pools={p['pool_id']:p for p in json.loads((ROOT.parent/str(count)/'pools.json').read_text())['pools']}
        before_weth=balance(WETH,HOLDER); assert before_weth>=route['amount_in']
        result={'catalog_pools':count,'solver':route,'initial_weth':before_weth,'steps':[]}
        out['routes'].append(result); actual_in=predicted_in=route['amount_in']
        for i,pair in enumerate(route['pool_ids']):
            tin,tout=route['tokens'][i:i+2]; p=pools[pair]; forward=p['token0']==tin
            r,s=(int(p['reserve0']),int(p['reserve1'])) if forward else (int(p['reserve1']),int(p['reserve0']))
            paid=predicted_in*(10000-p['fee_bps']); predicted_out=paid*s//(10000*r+paid)
            step={'step':i+1,'pair':pair,'token_in':tin,'token_out':tout,'transferred_input':actual_in,'solver_input':predicted_in,'solver_output':predicted_out}
            result['steps'].append(step)
            pair_before=balance(tin,pair); receiver_before=balance(tout,HOLDER)
            transfer=tx(tin,'0xa9059cbb'+word(pair)+word(actual_in)); step['transfer_receipt']=transfer
            step['pair_received']=balance(tin,pair)-pair_before
            if int(transfer['status'],16)!=1:step['outcome']='transfer reverted';break
            amount0,amount1=(0,predicted_out) if forward else (predicted_out,0)
            swap=tx(pair,'0x022c0d9f'+word(amount0)+word(amount1)+word(HOLDER)+word(128)+word(0)); step['swap_receipt']=swap
            step['actual_received']=balance(tout,HOLDER)-receiver_before
            if int(swap['status'],16)!=1:step['outcome']='swap reverted';break
            step['outcome']='success'; actual_in=step['actual_received']; predicted_in=predicted_out
        result['completed']=len(result['steps'])==len(route['pool_ids']) and all(s.get('outcome')=='success' for s in result['steps'])
        result['ending_weth']=balance(WETH,HOLDER)
        result['weth_balance_change']=result['ending_weth']-before_weth
        result['final_weth_received']=result['steps'][-1].get('actual_received',0) if result['completed'] else 0
        print(json.dumps({'catalog':count,'completed':result['completed'],'final_weth_received':result['final_weth_received'],'steps':[{k:s[k] for k in ('step','outcome','solver_output','actual_received','pair_received') if k in s} for s in result['steps']]}),flush=True)
except Exception as e:
    out['error']=repr(e); raise
finally:
    (ROOT/'execution.json').write_text(json.dumps(out,indent=2)+'\n')
    (ROOT/'rpc-transcript.json').write_text(json.dumps(raw,indent=2)+'\n')
