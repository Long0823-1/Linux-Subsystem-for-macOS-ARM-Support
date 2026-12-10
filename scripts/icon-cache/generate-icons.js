ObjC.import('Foundation');ObjC.import('AppKit');
function cls(n){return $.NSClassFromString(n)}
const args=ObjC.deepUnwrap($.NSProcessInfo.processInfo.arguments);
const listfile=args[args.length-2], outdir=args[args.length-1];
const fm=$.NSFileManager.defaultManager;
fm.createDirectoryAtPathWithIntermediateDirectoriesAttributesError(outdir,true,$(),null);
const list=ObjC.unwrap($.NSString.stringWithContentsOfFileEncodingError(listfile,$.NSUTF8StringEncoding,null)).split('\n').filter(x=>x.length>0);
const combos=[[16,1],[16,2],[18,1],[18,2],[24,1],[24,2],[32,1],[32,2],[128,1],[128,2],[256,1],[256,2],[512,2]];
const all=[];
for(let idx=0;idx<list.length;idx++){
 const path=list[idx];
 const dir=outdir+'/'+idx;
 fm.createDirectoryAtPathWithIntermediateDirectoriesAttributesError(dir,true,$(),null);
 try{
  const icon=cls('ISBundleIcon').alloc.initWithBundleURL($.NSURL.fileURLWithPath(path));
  const meta={path:path,digest:ObjC.unwrap(icon.digest.UUIDString),units:[]};
  for(const [size,scale] of combos){
   const d=cls('ISImageDescriptor').alloc.initWithSizeScale({width:size,height:size},scale);
   const req=cls('ISGenerationRequest').alloc.init;req.icon=icon;req.imageDescriptor=d;
   if(!meta.lsUUID){meta.lsUUID=ObjC.unwrap(req.lsDatabaseUUID.UUIDString);meta.seq=String(req.lsDatabaseSequenceNumber);}
   const img=req.generateImage;
   const rep=$.NSBitmapImageRep.alloc.initWithCGImage(img.CGImage);
   const png=rep.representationUsingTypeProperties($.NSBitmapImageFileTypePNG,$());
   const fn=size+'x'+scale+'.png';
   png.writeToFileAtomically(dir+'/'+fn,true);
   meta.units.push({size:size,scale:scale,file:fn});
  }
  all.push(meta);console.log(idx+' OK '+path+' '+meta.digest);
 }catch(e){console.log(idx+' ERR '+path+' '+e);all.push({path:path,error:String(e)});}
}
const data=$.NSString.alloc.initWithString(JSON.stringify(all)).dataUsingEncoding($.NSUTF8StringEncoding);
data.writeToFileAtomically(outdir+'/meta.json',true);
console.log('done '+all.length);
