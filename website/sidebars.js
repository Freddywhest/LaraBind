const section = (label, items) => ({type:'category', label, items, collapsible:false});
module.exports = {guide:[
  'index',
  section('Getting started', ['installation','first-call','laravel']),
  section('Using LaraBind', ['bindings','data','database','jobs','streams']),
  section('Operations', ['backends','deployment','troubleshooting']),
  section('Reference', ['reference','compatibility']),
]};
