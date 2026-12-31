// Metres relative to the centre of each 12 × 9.4 m department. A pose is the
// centre of the desk top, not the chair. Local +z runs from screen to sitter.
export function deskPlan(department, count) {
  const slots=[]
  const seat=(x,z,yaw=0)=>slots.push({x,z,yaw})
  const row=(xs,z,angles=[])=>xs.forEach((x,i)=>seat(x,z,angles[i]))
  const dense=count>=10
  if(dense){
    for(const z of [-2.34,.16,2.66])row([-3.78,-1.26,1.26,3.78],z)
  }else if(department===0){
    // Open square around a round meeting table.
    row([-3.75,-1.25,1.25,3.75],-2.37,[-.06,-.02,.02,.06])
    seat(-3.77,.25,-.68)
    seat(3.77,.25,.68)
    row([-2.8,2.8,0],2.73,[-.16,.16,0])
  }else if(department===1){
    // Two pairs of benches with a service aisle between the pairs.
    for(const z of [-2.22,.39])row([-3.97,-1.61,1.61,3.97],z)
    seat(0,2.95)
  }else if(department===2){
    for(const z of [-2.36,.1,2.56]){
      seat(-1.92,z,-.11)
      seat(.79,z+.18,.02)
      seat(3.45,z,.17)
    }
  }else if(department===3){
    for(const z of [-2.36,.1,2.56]){
      seat(-2.01,z,-.21)
      seat(.69,z+.22)
      seat(3.39,z,.21)
    }
  }else if(department===4){
    for(let i=0;i<3;i++){
      const z=-2.24+i*2.49
      for(const x of [-3.34,-.53,2.28])seat(x+.42*i,z,.17)
    }
  }else{
    for(const z of [-2.36,.08,2.52]){
      seat(-3.62,z+.17,-.1)
      seat(-.93,z,.12)
      seat(1.71,z+.17,.03)
    }
  }
  return {desks:slots.slice(0,count), vacancy:slots[count],dense}
}

export function localOffset(x,z,yaw,dx,dz){
  const cos=Math.cos(yaw),sin=Math.sin(yaw)
  return {x:x+dx*cos+dz*sin,z:z+dz*cos-dx*sin}
}
