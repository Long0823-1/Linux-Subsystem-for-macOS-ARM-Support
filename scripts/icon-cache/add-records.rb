require 'fiddle'
objc=Fiddle.dlopen('/usr/lib/libobjc.A.dylib');Fiddle.dlopen('/System/Library/PrivateFrameworks/IconServices.framework/IconServices')
GET=Fiddle::Function.new(objc['objc_getClass'],[Fiddle::TYPE_VOIDP],Fiddle::TYPE_VOIDP)
SEL=Fiddle::Function.new(objc['sel_registerName'],[Fiddle::TYPE_VOIDP],Fiddle::TYPE_VOIDP)
MSG=Fiddle::Function.new(objc['objc_msgSend'],[Fiddle::TYPE_VOIDP,Fiddle::TYPE_VOIDP,Fiddle::TYPE_VOIDP],Fiddle::TYPE_VOIDP)
MSG0=Fiddle::Function.new(objc['objc_msgSend'],[Fiddle::TYPE_VOIDP,Fiddle::TYPE_VOIDP],Fiddle::TYPE_VOIDP)
MSG2=Fiddle::Function.new(objc['objc_msgSend'],[Fiddle::TYPE_VOIDP,Fiddle::TYPE_VOIDP,Fiddle::TYPE_VOIDP,Fiddle::TYPE_LONG_LONG],Fiddle::TYPE_VOIDP)
def s(x);x+"\0";end
indexpath=ARGV[0];structpath=ARGV[1]
str=MSG.call(GET.call(s('NSString')),SEL.call(s('stringWithUTF8String:')),s(indexpath))
url=MSG.call(GET.call(s('NSURL')),SEL.call(s('fileURLWithPath:')),str)
obj=MSG0.call(GET.call(s('ISMutableStoreIndex')),SEL.call(s('alloc')))
obj=MSG2.call(obj,SEL.call(s('initWithStoreFileURL:capacity:')),url,4000)
data=File.binread(structpath);n=data.bytesize/136;ok=0
n.times{|i|ok+=MSG.call(obj,SEL.call(s('addValue:')),data[i*136,136]).to_i}
puts "added #{ok}/#{n}"
