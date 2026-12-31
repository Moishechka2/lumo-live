// Cut away whole occluders for an orthographic desk view. Clipping planes can
// slice through a colleague or through the joinery at the edge of the frame.
// Ranges refer to existing GPU batches; no extra draw call per desk or wall.
export function sightlines(){
  const sections=[]
  let chunk=null,previous=null
  function begin(x,z,kind='object'){
    chunk={x,z,kind,hidden:false,ranges:new Map(),screen:-1}
    sections.push(chunk)
  }
  function add(batch,index){
    if(!chunk)return
    let range=chunk.ranges.get(batch)
    if(!range){
      range={start:index,end:index}
      chunk.ranges.set(batch,range)
    }
    range.end=index+1
  }
  function bind(batch,mesh){
    batch.mesh=mesh
    batch.altitudes=Float32Array.from(batch.items,([matrix])=>matrix.elements[13])
    batch.items.length=0
  }
  function update(target,yaw,positions,full){
    if(!target&&!previous)return
    previous=target
    const sin=Math.sin(yaw),cos=Math.cos(yaw)
    for(const group of sections){
      let hide=false
      if(target){
        const x=group.x-target.x,z=group.z-target.z
        const along=x*sin+z*cos,across=Math.abs(x*cos-z*sin)
        if(group.kind==='windows')hide=cos<-.025
        else if(group.kind==='side')hide=x*sin>.04
        else if(group.kind==='back')hide=z*cos>.12&&across<7
        else hide=along>.85&&across<5
      }
      if(hide===group.hidden)continue
      group.hidden=hide
      for(const [{mesh,altitudes},{start,end}] of group.ranges){
        const m=mesh.instanceMatrix
        for(let i=start;i<end;i++)m.array[i*16+13]=hide?-500:altitudes[i]
        m.needsUpdate=true
      }
      if(group.screen>=0){
        for(let i=group.screen+1;i<group.screen+18;i+=3)positions.array[i]=hide?-500:full[i]
        positions.needsUpdate=true
      }
    }
  }
  return {begin,add,bind,current:()=>chunk,screen(offset){chunk.screen=offset},end(){chunk=null},update}
}
